#!/usr/bin/env python3
"""Hourly hit-and-run check for private trackers, reported through Alertmanager.

Everything that identifies a tracker comes from the environment (the 1Password
item hnr-check, one numbered set of fields per tracker), so this file and the
repo stay generic. Adding a tracker means adding fields with the next number:

  HNR_CHECK_n_ALIAS              label value in alerts
  HNR_CHECK_n_URL                the page listing open hit-and-runs
  HNR_CHECK_n_COOKIE             session cookie, sent as the Cookie header
  HNR_CHECK_n_LOGGED_IN_PATTERN  regex present only on a logged-in page
  HNR_CHECK_n_COUNT_PATTERN      regex whose group 1 is the HnR count; must match once
  HNR_CHECK_n_ROW_PATTERN        optional regex per HnR row: named groups id and name,
                                 any other named group (ratio, seeded) shown as "<group> <value>"

The count is authoritative and has to be found, so a changed layout reports
TrackerPageUnrecognised instead of reading as "0 HnRs". Rows only add detail:
when they do not add up to the count, one alert carries the count instead.

Each run re-posts what is still true (endsAt a few hours out) and resolves what
no longer is, so Alertmanager owns notify-once, reminders and resolved notices.
When the page cannot be read, open alerts are extended rather than left to
expire, so an outage never sends a false "resolved".
"""

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ALERTMANAGER = os.environ.get(
    "ALERTMANAGER", "http://alertmanager-operated.observability.svc.cluster.local:9093"
)
USER_AGENT = os.environ.get(
    "USER_AGENT", "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0"
)
# Outlasts two missed hourly runs.
TTL = 3 * 3600
# Just over one run: TrackerCheckFailing stays alive only while runs keep failing,
# and its route's groupWait decides how long that must last before it notifies.
FAIL_TTL = 65 * 60
FETCH_ATTEMPTS = 3
FETCH_RETRY_SECONDS = 20
JOB = "hnr-check"
MANAGED = ("TrackerHnROpen", "TrackerSessionExpired", "TrackerPageUnrecognised", "TrackerCheckFailing")


def log(msg):
    print(f"[hnr-check] {msg}", flush=True)


def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def trackers(env=os.environ):
    found = []
    for key in env:
        m = re.fullmatch(r"HNR_CHECK_(\d+)_URL", key)
        if m:
            n = int(m.group(1))
            p = f"HNR_CHECK_{n}_"
            found.append({
                "n": n,
                "alias": env.get(p + "ALIAS") or f"tracker-{n}",
                "url": env[key],
                "cookie": env.get(p + "COOKIE", ""),
                "logged_in": env.get(p + "LOGGED_IN_PATTERN", ""),
                "count": env.get(p + "COUNT_PATTERN", ""),
                "row": env.get(p + "ROW_PATTERN", ""),
            })
    return sorted(found, key=lambda t: t["n"])


def fetch(t):
    req = urllib.request.Request(t["url"], headers={"Cookie": t["cookie"], "User-Agent": USER_AGENT})
    last = None
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            if attempt < FETCH_ATTEMPTS:
                time.sleep(FETCH_RETRY_SECONDS)
    raise RuntimeError(f"fetch failed after {FETCH_ATTEMPTS} attempts: {type(last).__name__}: {last}")


def am_request(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        ALERTMANAGER + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def active_alerts(alias):
    q = urllib.parse.urlencode(
        [("filter", f'job="{JOB}"'), ("filter", f'tracker="{alias}"'),
         ("active", "true"), ("silenced", "true"), ("inhibited", "true")]
    )
    return [a for a in am_request("GET", "/api/v2/alerts?" + q) if a["labels"].get("alertname") in MANAGED]


def alert(t, name, ttl, summary, description, **labels):
    # Without startsAt, Alertmanager sets it to endsAt, hours ahead, and then
    # rejects the resolve with 400 because it ends before it starts.
    now = time.time()
    return {
        "labels": {"alertname": name, "severity": "warning", "namespace": "observability",
                   "job": JOB, "tracker": t["alias"], **labels},
        "annotations": {"summary": summary, "description": description},
        "startsAt": iso(now),
        "endsAt": iso(now + ttl),
    }


def identity(a):
    return tuple(sorted(a["labels"].items()))


def repost(a, ends):
    """An alert read back from Alertmanager, trimmed to what the POST API takes."""
    return {"labels": a["labels"], "annotations": a.get("annotations", {}),
            "startsAt": a["startsAt"], "endsAt": iso(ends)}


def strip_tags(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def evaluate(t, html):
    """Alerts that are true for this page. None for the HnR part means "unknown":
    keep whatever HnR alerts are open."""
    a = t["alias"]
    if not t["logged_in"] or not re.search(t["logged_in"], html):
        return [alert(t, "TrackerSessionExpired", TTL, f"{a}: logged out, HnR check is blind.",
                      f"The {a} page did not show the logged-in marker. Log in in a browser, copy the "
                      f"session cookie into HNR_CHECK_{t['n']}_COOKIE in the 1Password item hnr-check, "
                      "and wait for the next hourly run.")], None
    counts = re.findall(t["count"], html) if t["count"] else []
    if len(counts) != 1 or not str(counts[0]).isdigit():
        return [alert(t, "TrackerPageUnrecognised", TTL, f"{a}: HnR page not recognised.",
                      f"HNR_CHECK_{t['n']}_COUNT_PATTERN matched {len(counts)} times (needs exactly 1 "
                      "number). The page layout probably changed: update the patterns in the 1Password "
                      "item hnr-check.")], None
    n = int(counts[0])
    if n == 0:
        return [], []
    rows = []
    if t["row"]:
        for m in re.finditer(t["row"], html, re.S):
            g = {k: strip_tags(v or "") for k, v in m.groupdict().items()}
            rows.append({"id": g.pop("id", ""), "name": g.pop("name", ""),
                         "detail": ", ".join(f"{k} {v}" for k, v in g.items() if v)})
    if len(rows) == n and all(r["id"] for r in rows):
        hnrs = [alert(t, "TrackerHnROpen", TTL,
                      f"{a} HnR: {r['name'] or r['id']}" + (f" ({r['detail']})" if r["detail"] else ""),
                      f"{n} open on {a}. Seed it until it clears, or clear it with upload credit.",
                      torrent=r["id"]) for r in rows]
    else:
        hnrs = [alert(t, "TrackerHnROpen", TTL, f"{a}: {n} HnR torrent(s) open.",
                      f"{n} open on {a}; the rows could not be read individually ({len(rows)} parsed). "
                      "Check the HnR page.", torrent="unknown")]
    return [], hnrs


def run_tracker(t):
    a = t["alias"]
    active = active_alerts(a)
    now = time.time()
    try:
        html = fetch(t)
    except RuntimeError as e:
        log(f"{a}: {e}")
        post = [alert(t, "TrackerCheckFailing", FAIL_TTL, f"{a}: HnR check cannot reach the tracker.",
                      f"Every hourly fetch has failed for a while; the last error was: {e}. Open HnRs "
                      "are kept as they were.")]
        post += [repost(x, now + TTL) for x in active if x["labels"]["alertname"] == "TrackerHnROpen"]
        am_request("POST", "/api/v2/alerts", post)
        return

    problems, hnrs = evaluate(t, html)
    post = list(problems)
    if hnrs is None:
        post += [repost(x, now + TTL) for x in active if x["labels"]["alertname"] == "TrackerHnROpen"]
        log(f"{a}: {problems[0]['labels']['alertname']}")
    else:
        post += hnrs
        log(f"{a}: logged in, {len(hnrs) and hnrs[0]['annotations']['summary'] or '0 HnRs'}"
            f"{' (+%d more)' % (len(hnrs) - 1) if len(hnrs) > 1 else ''}")
    keep = {identity(x) for x in post}
    resolved = [repost(x, now) for x in active if identity(x) not in keep]
    for x in resolved:
        log(f"{a}: resolving {x['labels']['alertname']} {x['labels'].get('torrent', '')}".rstrip())
    if post or resolved:
        am_request("POST", "/api/v2/alerts", post + resolved)


def main():
    ts = trackers()
    if not ts:
        log("no trackers configured (no HNR_CHECK_<n>_URL in the environment)")
        return 1
    failed = 0
    for t in ts:
        try:
            run_tracker(t)
        except Exception as e:  # noqa: BLE001 - one tracker must not stop the others
            log(f"{t['alias']}: ERROR {type(e).__name__}: {e}")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
