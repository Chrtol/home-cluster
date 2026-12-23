"""Mirror LoadBalancer Service IPs into IPMaze as VIPs (one-way).

VIPs have no ownership field in IPMaze, so the ones this job manages are
recognised by MARKER at the start of their description. Anything else is
manual and never changed: a clash is logged and skipped.
"""

import ipaddress
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

MARKER = "[cilium]"
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"


def request(method, url, token, body=None, context=None):
    req = urllib.request.Request(
        url,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=context) as resp:
        return json.load(resp)


def list_services():
    with open(f"{SA_DIR}/token") as f:
        token = f.read().strip()
    context = ssl.create_default_context(cafile=f"{SA_DIR}/ca.crt")
    url = "https://kubernetes.default.svc/api/v1/services"
    return request("GET", url, token, context=context)["items"]


def desired_vips(services):
    """Return ({ip: (hostname, description)}, hostnames still waiting for an IP).

    Services can share one address (Cilium sharing keys) while IPMaze allows one
    VIP per address, so they are grouped by IP and named after the first.
    """
    by_ip, pending = {}, set()
    for svc in services:
        if svc["spec"].get("type") != "LoadBalancer":
            continue
        name = f'{svc["metadata"]["name"]}.{svc["metadata"]["namespace"]}'
        ingress = svc.get("status", {}).get("loadBalancer", {}).get("ingress") or []
        ips = [i["ip"] for i in ingress if i.get("ip")]
        if not ips:
            pending.add(name)
        # IPMaze is IPv4 only.
        for ip in ips:
            if ipaddress.ip_address(ip).version == 4:
                by_ip.setdefault(ip, set()).add(name)

    wanted, used = {}, set()
    for ip in sorted(by_ip, key=ipaddress.ip_address):
        names = sorted(by_ip[ip])
        hostname = names[0]
        if hostname in used:
            hostname = f"{hostname}-{ip}"
        used.add(hostname)
        wanted[ip] = (hostname, f"{MARKER} {', '.join(names)}"[:500])
    return wanted, pending


def make_plan(wanted, pending, vips, networks, cluster_id):
    """Return (deletes, updates, creates, problems)."""
    owned = [v for v in vips if (v.get("description") or "").startswith(MARKER)]
    manual = [v for v in vips if v not in owned]
    manual_ips = {v["ip"] for v in manual}
    manual_names = {v["hostname"] for v in manual}

    deletes, updates, creates, problems = [], [], [], []
    kept = set()
    for vip in owned:
        hostname, description = wanted.get(vip["ip"], (None, None))
        if hostname == vip["hostname"]:
            kept.add(vip["ip"])
            changes = {}
            if description != vip["description"]:
                changes["description"] = description
            # Only fill an empty link: another cluster is the user's choice.
            if cluster_id and not vip.get("cluster_id"):
                changes["cluster_id"] = cluster_id
            if changes:
                updates.append((vip, changes))
        elif hostname is None and vip["hostname"] in pending:
            print(f'KEEP {vip["ip"]} {vip["hostname"]}: Service has no IP right now')
        else:
            deletes.append(vip)

    for ip, (hostname, description) in wanted.items():
        if ip in kept:
            continue
        if ip in manual_ips or hostname in manual_names:
            problems.append(f"{ip} {hostname}: a manual VIP has this IP or name")
            continue
        matches = [
            n for n in networks
            if n.get("kind", "site") == "site"
            and ipaddress.ip_address(ip) in ipaddress.ip_network(n["subnet"], strict=False)
        ]
        if len(matches) != 1:
            problems.append(f"{ip} {hostname}: {len(matches)} IPMaze networks contain it")
            continue
        creates.append({
            "network_id": matches[0]["id"],
            "ip": ip,
            "hostname": hostname,
            "description": description,
            "cluster_id": cluster_id,
        })
    return deletes, updates, creates, problems


def main():
    base = os.environ["IPMAZE_URL"].rstrip("/")
    token = os.environ["IPMAZE_TOKEN"]
    dry_run = os.environ.get("DRY_RUN", "true").lower() != "false"

    wanted, pending = desired_vips(list_services())
    if not wanted:
        print("No LoadBalancer IPs found; refusing to continue, nothing changed")
        return 1

    vips = request("GET", f"{base}/api/vips", token)
    networks = request("GET", f"{base}/api/networks", token)

    cluster_name = os.environ.get("IPMAZE_CLUSTER", "")
    cluster_id = None
    if cluster_name:
        clusters = request("GET", f"{base}/api/clusters", token)
        cluster_id = next((c["id"] for c in clusters if c["name"] == cluster_name), None)
        if cluster_id is None:
            print(f"WARNING cluster {cluster_name!r} not found; VIPs are left without one")

    deletes, updates, creates, problems = make_plan(
        wanted, pending, vips, networks, cluster_id
    )

    failed = 0

    def apply(label, method, path, body=None):
        nonlocal failed
        print(("DRY-RUN " if dry_run else "") + label)
        if dry_run:
            return
        try:
            request(method, f"{base}{path}", token, body)
        except urllib.error.HTTPError as err:
            detail = err.read(300).decode(errors="replace")
            if err.code == 409:
                problems.append(f"{label}: {detail}")
            else:
                failed += 1
                print(f"ERROR {label}: HTTP {err.code} {detail}")

    # Deletes go first so a moved name or address is free again.
    for vip in deletes:
        apply(f'DELETE {vip["ip"]} {vip["hostname"]}', "DELETE", f'/api/vips/{vip["id"]}')
    for vip, body in updates:
        apply(f'UPDATE {vip["ip"]} {vip["hostname"]} ({", ".join(body)})', "PUT", f'/api/vips/{vip["id"]}', body)
    for body in creates:
        apply(f'CREATE {body["ip"]} {body["hostname"]}', "POST", "/api/vips", body)

    for problem in problems:
        print(f"SKIPPED {problem}")
    print(
        f"{'Planned' if dry_run else 'Done'}: {len(wanted)} IPs, {len(creates)} create, "
        f"{len(updates)} update, {len(deletes)} delete, {len(problems)} skipped, {failed} failed"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
