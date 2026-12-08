#!/usr/bin/env python3
"""Report the CVE difference for every container image a pull request changes,
and check the signature of every OCI chart it changes.

usage: image-scan.py BASE_SHA HEAD_SHA OUTPUT_MARKDOWN

Image references are read from the YAML files under kubernetes/ that differ
between the two commits: `repository` + `tag` (+ optional `registry`) maps and
`image` / `imageName` strings. Each changed reference is scanned with Trivy
before and after, using the same filter as trivy-operator in the cluster
(HIGH and CRITICAL, fixable only), and the difference is written as markdown.

Each OCIRepository whose url or ref changed is checked with `cosign verify`
against the identities in its own `spec.verify`, so the PR shows what Flux
will enforce at deploy time.

Never exits non-zero for scan problems: the report says what failed instead.
"""
import json
import os
import subprocess
import sys

import yaml

TRIVY_IMAGE = os.environ["TRIVY_IMAGE"]
COSIGN_IMAGE = os.environ["COSIGN_IMAGE"]
CACHE_VOLUME = "trivy-cache"
MAX_LISTED = 15
MARKER = "<!-- image-scan -->"
NOTHING_CHANGED = "No container images or OCI charts changed."


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False)


def changed_files(base, head):
    out = git("diff", "--name-only", f"{base}...{head}", "--", "kubernetes/").stdout
    return [p for p in out.splitlines() if p.endswith((".yaml", ".yml"))]


def file_at(rev, path):
    r = git("show", f"{rev}:{path}")
    return r.stdout if r.returncode == 0 else ""


def walk(node, refs):
    if isinstance(node, dict):
        repo, tag = node.get("repository"), node.get("tag")
        if isinstance(repo, str) and tag is not None and not isinstance(tag, (dict, list)):
            registry = node.get("registry")
            full = f"{registry}/{repo}" if isinstance(registry, str) and registry else repo
            refs.add(f"{full}:{tag}")
        for key, value in node.items():
            if key in ("image", "imageName") and isinstance(value, str) and (":" in value or "@" in value):
                refs.add(value)
            else:
                walk(value, refs)
    elif isinstance(node, list):
        for item in node:
            walk(item, refs)


def image_refs(text):
    refs = set()
    try:
        for doc in yaml.safe_load_all(text):
            walk(doc, refs)
    except yaml.YAMLError:
        return set()
    # Flux post-build substitutions can't be resolved here.
    return {r.strip() for r in refs if "${" not in r and "{{" not in r and " " not in r.strip()}


def repo_of(ref):
    name = ref.split("@", 1)[0]
    last = name.rsplit("/", 1)[-1]
    return name.rsplit(":", 1)[0] if ":" in last else name


def without_digest(ref):
    return ref.split("@", 1)[0]


def changed_pairs(base, head):
    pairs = set()
    for path in changed_files(base, head):
        before, after = image_refs(file_at(base, path)), image_refs(file_at(head, path))
        for new in sorted(after - before):
            old = next((r for r in sorted(before - after) if repo_of(r) == repo_of(new)), None)
            pairs.add((old, new))
    return sorted(pairs, key=lambda p: p[1])


def scan_target(ref):
    # "name:tag@sha256:…" scans the digest; the tag is only for the reader.
    if "@" in ref:
        return f"{repo_of(ref)}@{ref.split('@', 1)[1]}"
    return ref


def scan(ref):
    cmd = [
        "docker", "run", "--rm", "-v", f"{CACHE_VOLUME}:/cache", TRIVY_IMAGE,
        "image", "--cache-dir", "/cache", "--quiet", "--format", "json",
        "--scanners", "vuln", "--severity", "HIGH,CRITICAL", "--ignore-unfixed",
        "--timeout", "10m", scan_target(ref),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        lines = [l for l in r.stderr.strip().splitlines() if l.strip()]
        return None, (lines[-1] if lines else f"trivy exited {r.returncode}")[:200]
    vulns = {}
    for result in json.loads(r.stdout).get("Results") or []:
        for v in result.get("Vulnerabilities") or []:
            vulns[(v["VulnerabilityID"], v["PkgName"])] = v
    return vulns, None


def oci_repositories(text):
    found = {}
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return found
    for doc in docs:
        if not isinstance(doc, dict) or doc.get("kind") != "OCIRepository":
            continue
        meta, spec = doc.get("metadata") or {}, doc.get("spec") or {}
        url = spec.get("url")
        if isinstance(url, str) and "${" not in url:
            found[(meta.get("namespace"), meta.get("name"))] = spec
    return found


def chart_ref(spec):
    ref = spec.get("ref") or {}
    name = spec["url"].removeprefix("oci://")
    tag, digest = ref.get("tag"), ref.get("digest")
    out = f"{name}:{tag}" if tag else name
    return f"{out}@{digest}" if digest else out


def changed_charts(base, head):
    charts = []
    for path in changed_files(base, head):
        before, after = oci_repositories(file_at(base, path)), oci_repositories(file_at(head, path))
        for key, spec in after.items():
            old = before.get(key)
            if old and (old.get("url"), old.get("ref")) == (spec.get("url"), spec.get("ref")):
                continue
            charts.append((chart_ref(old) if old else None, chart_ref(spec), spec.get("verify")))
    return sorted({(o, n): v for o, n, v in charts}.items(), key=lambda c: c[0][1])


def cosign_verify(ref, identity):
    cmd = [
        "docker", "run", "--rm", COSIGN_IMAGE, "verify", "--output", "json",
        "--certificate-oidc-issuer-regexp", identity.get("issuer", ""),
        "--certificate-identity-regexp", identity.get("subject", ""),
        ref,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=300)
    if r.returncode != 0:
        lines = [l for l in r.stderr.strip().splitlines() if l.strip()]
        return None, (lines[-1] if lines else f"cosign exited {r.returncode}")[:200]
    try:
        signer = json.loads(r.stdout)[0]["optional"]["Subject"]
    except (ValueError, LookupError, TypeError):
        signer = "an allowed identity"
    return signer, None


def signature(ref, verify):
    if not verify:
        return "no `verify` in the OCIRepository, not checked"
    identities = verify.get("matchOIDCIdentity") or []
    if verify.get("provider") != "cosign" or not identities:
        return "key-based or non-cosign verify, not checked"
    # Flux accepts a signature that matches any listed identity; cosign takes one pair per run.
    err = None
    for identity in identities:
        try:
            signer, err = cosign_verify(ref, identity)
        except subprocess.TimeoutExpired:
            signer, err = None, "cosign timed out"
        if signer:
            return f"✅ signed by `{signer}`"
    return f"❌ {err}"


def count(vulns, severity):
    return sum(1 for v in vulns.values() if v.get("Severity") == severity)


def short(ref):
    return ref.split("@", 1)[0].rsplit(":", 1)[-1] if ref else "—"


def listing(title, vulns):
    if not vulns:
        return []
    rows = sorted(vulns.values(), key=lambda v: (v["Severity"] != "CRITICAL", v["VulnerabilityID"]))
    out = [f"**{title}**", ""]
    for v in rows[:MAX_LISTED]:
        fixed = f" → fixed in `{v['FixedVersion']}`" if v.get("FixedVersion") else ""
        out.append(f"- {v['Severity']} [{v['VulnerabilityID']}](https://avd.aquasec.com/nvd/{v['VulnerabilityID'].lower()}) `{v['PkgName']}` `{v.get('InstalledVersion', '')}`{fixed}")
    if len(rows) > MAX_LISTED:
        out.append(f"- …and {len(rows) - MAX_LISTED} more")
    out.append("")
    return out


def main():
    base, head, output = sys.argv[1:4]
    pairs = changed_pairs(base, head)
    charts = changed_charts(base, head)
    lines = [MARKER, "### Image CVE scan", ""]
    if not pairs and not charts:
        lines.append(NOTHING_CHANGED)
    elif not pairs:
        lines.append("No container image references changed.")
    else:
        lines += [
            "Trivy, HIGH + CRITICAL with a fix available (same filter as trivy-operator).",
            "",
            "| Image | Change | Critical | High | Fixed | New |",
            "|---|---|---|---|---|---|",
        ]
        details = []
        for old, new in pairs:
            repo = repo_of(new)
            if old and without_digest(old) == without_digest(new) and "@" not in old:
                lines.append(f"| `{repo}` | digest pin `{short(new)}` | | | | same image, not scanned |")
                continue
            new_vulns, new_err = scan(new)
            old_vulns, old_err = scan(old) if old else ({}, None)
            change = f"`{short(old)}` → `{short(new)}`" if old else f"added `{short(new)}`"
            if new_err:
                lines.append(f"| `{repo}` | {change} | | | | scan failed: {new_err} |")
                continue
            if old_err:
                old_vulns = None
            fixed = {} if old_vulns is None else {k: v for k, v in old_vulns.items() if k not in new_vulns}
            added = new_vulns if old_vulns is None else {k: v for k, v in new_vulns.items() if k not in old_vulns}

            def cell(sev):
                now = count(new_vulns, sev)
                return str(now) if old_vulns is None else f"{count(old_vulns, sev)} → {now}"

            new_cell = f"**{len(added)}**" if added and old_vulns is not None else ("old scan failed" if old_vulns is None else "0")
            lines.append(f"| `{repo}` | {change} | {cell('CRITICAL')} | {cell('HIGH')} | {len(fixed)} | {new_cell} |")
            body = listing("Introduced", added if old_vulns is not None else {}) + listing("Fixed by this update", fixed)
            if body:
                details += [f"<details><summary><code>{repo}</code></summary>", "", *body, "</details>", ""]
        lines += ["", *details]
    if charts:
        lines += [
            "", "### OCI chart signatures", "",
            "`cosign verify` against the identities in each OCIRepository's `spec.verify`.",
            "",
            "| Chart | Change | Signature |",
            "|---|---|---|",
        ]
        for (old, new), verify in charts:
            if old and without_digest(old) == without_digest(new):
                change = f"digest pin `{short(new)}`"
            else:
                change = f"`{short(old)}` → `{short(new)}`" if old else f"added `{short(new)}`"
            lines.append(f"| `{repo_of(new)}` | {change} | {signature(new, verify)} |")
    with open(output, "w") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
