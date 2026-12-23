"""Mirror OPNsense ISC DHCP reservations into IPMaze as hosts (one-way).

Managed hosts carry external_source=SOURCE and external_id=<interface>/<MAC>.
Any other host is manual and never changed: a clash is logged and skipped.
"""

import base64
import ipaddress
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

SOURCE = "opnsense"


def request(method, url, auth, body=None, context=None):
    req = urllib.request.Request(
        url,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": auth,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=context) as resp:
        return json.load(resp)


def list_reservations():
    pair = f'{os.environ["OPNSENSE_API_KEY"]}:{os.environ["OPNSENSE_API_SECRET"]}'
    auth = "Basic " + base64.b64encode(pair.encode()).decode()
    # The firewall serves its own certificate on the LAN address.
    context = ssl._create_unverified_context()
    data = request(
        "POST",
        os.environ["OPNSENSE_URL"].rstrip("/") + "/api/dhcpv4/leases/searchLease",
        auth,
        {"current": 1, "rowCount": -1},
        context=context,
    )
    # A partial list would look like removed reservations.
    if len(data["rows"]) != int(data["total"]):
        raise RuntimeError(f'got {len(data["rows"])} of {data["total"]} leases')
    return [r for r in data["rows"] if r.get("type") == "static"]


def desired_hosts(rows):
    """Return ({external_id: host}, external_ids present in OPNsense, problems)."""
    wanted, present, problems, names, ips = {}, set(), [], set(), set()
    for row in sorted(rows, key=lambda r: (r.get("if") or "", r.get("address") or "", r.get("mac") or "")):
        mac = (row.get("mac") or "").replace("-", ":").upper()
        ip, descr = row.get("address") or "", (row.get("descr") or "").strip()
        label = f'{ip or "no address"} {row.get("hostname") or descr or mac or "unnamed"}'
        if not mac:
            problems.append(f"{label}: reservation has no MAC")
            continue
        key = f'{row.get("if") or ""}/{mac}'
        present.add(key)
        if not ip:
            problems.append(f"{label}: reservation has no fixed address")
            continue
        if key in wanted or ip in ips:
            problems.append(f"{label}: MAC or IP is reserved twice")
            continue
        name = (row.get("hostname") or descr or f"dhcp-{mac.replace(':', '').lower()}")[:64]
        if name in names:
            name = f"{name[:48]}-{ip}"
        names.add(name)
        ips.add(ip)
        wanted[key] = {"hostname": name, "description": descr[:500], "ip": ip, "mac": mac}
    return wanted, present, problems


def network_for(ip, networks):
    matches = [
        n for n in networks
        if n.get("kind", "site") == "site"
        and ipaddress.ip_address(ip) in ipaddress.ip_network(n["subnet"], strict=False)
    ]
    return matches[0]["id"] if len(matches) == 1 else None


def main():
    base = os.environ["IPMAZE_URL"].rstrip("/")
    auth = f'Bearer {os.environ["IPMAZE_TOKEN"]}'
    dry_run = os.environ.get("DRY_RUN", "true").lower() != "false"

    wanted, present, problems = desired_hosts(list_reservations())
    if not wanted:
        for problem in problems:
            print(f"SKIPPED {problem}")
        print("No usable reservations found; refusing to continue, nothing changed")
        return 1

    def get(path):
        return request("GET", f"{base}{path}", auth)

    hosts, interfaces = get("/api/hosts"), get("/api/interfaces")
    networks, labels = get("/api/networks"), get("/api/labels")

    owned = {h["external_id"]: h for h in hosts if h.get("external_source") == SOURCE}
    owned_ids = {h["id"] for h in owned.values()}
    names = {h["id"]: h["hostname"] for h in hosts}
    manual_names = {h["hostname"].lower() for h in hosts if h["id"] not in owned_ids}
    taken, manual_macs, nics = {}, {}, {}
    for nic in interfaces:
        if nic["host_id"] in owned_ids:
            nics.setdefault(nic["host_id"], []).append(nic)
            continue
        if nic.get("ip"):
            taken[nic["ip"]] = f'host {names.get(nic["host_id"])}'
        if nic.get("mac"):
            manual_macs[nic["mac"]] = names.get(nic["host_id"])
    for vip in get("/api/vips"):
        taken[vip["ip"]] = f'VIP {vip["hostname"]}'
    for appliance in get("/api/appliances"):
        if appliance.get("management_ip"):
            taken[appliance["management_ip"]] = f'appliance {appliance.get("name")}'
        if appliance.get("management_mac"):
            manual_macs[appliance["management_mac"]] = appliance.get("name")

    counts = {"create": 0, "update": 0, "delete": 0, "failed": 0}

    def apply(label, method, path, body=None, count=None):
        """Return the response, or None in a dry run or on failure."""
        print(("DRY-RUN " if dry_run else "") + label)
        if dry_run:
            if count:
                counts[count] += 1
            return None
        try:
            result = request(method, f"{base}{path}", auth, body)
        except urllib.error.HTTPError as err:
            detail = err.read(300).decode(errors="replace")
            if err.code == 409:
                problems.append(f"{label}: {detail}")
            else:
                counts["failed"] += 1
                print(f"ERROR {label}: HTTP {err.code} {detail}")
            return None
        if count:
            counts[count] += 1
        return result

    # Deletes go first so a moved name or address is free again.
    for key, host in owned.items():
        if key not in present:
            apply(f'DELETE {host["hostname"]} ({key})', "DELETE", f'/api/hosts/{host["id"]}', count="delete")

    creates, updates = [], []
    for key, want in wanted.items():
        text = f'{want["ip"]} {want["hostname"]}'
        network_id = network_for(want["ip"], networks)
        if network_id is None:
            problems.append(f"{text}: not in exactly one IPMaze network")
        elif want["ip"] in taken:
            problems.append(f'{text}: address already used by {taken[want["ip"]]}')
        elif want["mac"] in manual_macs:
            problems.append(f'{text}: MAC already on manual entry {manual_macs[want["mac"]]}')
        elif want["hostname"].lower() in manual_names:
            problems.append(f"{text}: a manual host has this name")
        elif key in owned:
            updates.append((owned[key], want, network_id))
        else:
            creates.append((key, want, network_id))

    label_id = next((x["id"] for x in labels if x["name"] == SOURCE), None)
    if label_id is None and (creates or updates):
        created = apply(f"CREATE label {SOURCE}", "POST", "/api/labels", {"name": SOURCE})
        label_id = created and created["id"]

    def nic_of(host, mac):
        return next((n for n in nics.get(host["id"], []) if n.get("mac") == mac), None)

    # Two reservations that swapped addresses would block each other forever,
    # so an address that another managed host now needs is released first.
    needed = {w["ip"]: h["id"] for h, w, _ in updates} | {w["ip"]: None for _, w, _ in creates}
    for host, want, _ in updates:
        nic = nic_of(host, want["mac"])
        if nic and nic.get("ip") and nic["ip"] != want["ip"] and nic["ip"] in needed:
            released = apply(
                f'RELEASE {nic["ip"]} {host["hostname"]}', "PUT", f'/api/interfaces/{nic["id"]}',
                {"ip": None, "addressing": "none"},
            )
            if released:
                nic.update(released)

    for host, want, network_id in updates:
        changes = {}
        if host["hostname"] != want["hostname"]:
            changes["hostname"] = want["hostname"]
        # An empty OPNsense description leaves one written in IPMaze alone.
        if want["description"] and host.get("description") != want["description"]:
            changes["description"] = want["description"]
        if label_id and label_id not in host["label_ids"]:
            changes["label_ids"] = host["label_ids"] + [label_id]
        if changes:
            apply(
                f'UPDATE {want["ip"]} {want["hostname"]} ({", ".join(changes)})',
                "PUT", f'/api/hosts/{host["id"]}', changes, count="update",
            )
        nic = nic_of(host, want["mac"])
        address = {"ip": want["ip"], "network_id": network_id, "addressing": "static"}
        if nic is None:
            apply(
                f'UPDATE {want["ip"]} {want["hostname"]} (add interface)', "POST", "/api/interfaces",
                {**address, "host_id": host["id"], "mac": want["mac"]}, count="update",
            )
        elif any(nic.get(k) != v for k, v in address.items()):
            apply(
                f'UPDATE {want["ip"]} {want["hostname"]} (address was {nic.get("ip")})',
                "PUT", f'/api/interfaces/{nic["id"]}', address, count="update",
            )

    for key, want, network_id in creates:
        text = f'{want["ip"]} {want["hostname"]}'
        host = apply(
            f"CREATE {text}", "POST", "/api/hosts",
            {
                "hostname": want["hostname"],
                "description": want["description"] or None,
                "external_source": SOURCE,
                "external_id": key,
                "label_ids": [label_id] if label_id else [],
            },
            count="create",
        )
        if host:
            apply(
                f"  interface {text}", "POST", "/api/interfaces",
                {
                    "host_id": host["id"], "network_id": network_id, "ip": want["ip"],
                    "mac": want["mac"], "addressing": "static",
                },
            )

    for problem in problems:
        print(f"SKIPPED {problem}")
    print(
        f"{'Planned' if dry_run else 'Done'}: {len(wanted)} reservations, "
        f"{counts['create']} create, {counts['update']} update, {counts['delete']} delete, "
        f"{len(problems)} skipped, {counts['failed']} failed"
    )
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
