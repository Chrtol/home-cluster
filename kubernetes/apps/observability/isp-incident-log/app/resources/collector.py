#!/usr/bin/env python3
"""ISP incident log: turn Prometheus + Loki data into durable Postgres rows.

Prometheus and Loki keep 14 days; this keeps the evidence for complaints to the ISP.
Stdlib only, so it runs on a plain python:alpine image. It writes SQL; psql loads it.

Incidents are owned by the local day they start on. A run covers whole local days,
reads from 2 h before the first day until now (so an incident that crosses midnight is
seen whole), replaces the computed columns of incidents starting in those days and keeps
the hand-written `note` column.

  collector.py                       # previous local day, live
  collector.py --days 13             # backfill; 13 keeps the first day inside the 14-day retention
  collector.py --from-files DIR      # every day in a saved raw-evidence dump
  collector.py ... --report --mask   # print the incident list (public IPs masked)
"""
import argparse
import bisect
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

if not os.environ.get("TZ"):
    sys.exit("TZ is not set (the HelmRelease sets it from SECRET_TIMEZONE)")
TZ = ZoneInfo(os.environ["TZ"])
PROM_URL = os.environ.get("PROM_URL", "http://kube-prometheus-stack-prometheus.observability.svc:9090")
LOKI_URL = os.environ.get("LOKI_URL", "http://loki-headless.observability.svc.cluster.local:3100")
GATEWAY = os.environ.get("GATEWAY", "WAN_GW")
WAN_IF = os.environ.get("WAN_IF", "igc3")
# wg1 is the tunnel to vps2, in use since 2026-12-13. To backfill older days, set
# TUNNEL_PEER to the old server's peer: vps-wg0, or vps-wg-0 before its rename.
TUNNEL_PEER = os.environ.get("TUNNEL_PEER")
TUNNEL_SELECTOR = f'peer_name="{TUNNEL_PEER}"' if TUNNEL_PEER else 'device="wg1"'
MERGE_GAP_S = int(os.environ.get("MERGE_GAP_MIN", "10")) * 60
LOOKBACK_S = 2 * 3600
STEP = 60

# Same thresholds as the alert rules (OPNsenseGatewayPacketLoss, -HighLatency, InternetHighLatency).
LOSS_PCT = 5.0
RTT_MS = 100.0
SMOKEPING_MEDIAN_S = 0.040
LATENCY_MIN_MINUTES = 5
TUNNEL_STALE_S = 180
SEVERITY = {"down": 3, "loss": 2, "delay": 1, "latency": 0}

PROM_QUERIES = {
    "gw_status": f'opnsense_gateways_status{{name="{GATEWAY}"}}',
    "gw_loss": f'opnsense_gateways_loss_percentage{{name="{GATEWAY}"}}',
    "gw_rtt": f'opnsense_gateways_rtt_milliseconds{{name="{GATEWAY}"}}',
    "smokeping_median_s": 'histogram_quantile(0.5, sum by (target, le) '
                          '(rate(smokeping_response_duration_seconds_bucket[2m])))',
    "smokeping_loss_ratio": '1 - sum by (target) (rate(smokeping_response_duration_seconds_count[2m])) '
                            '/ sum by (target) (rate(smokeping_requests_total[2m]))',
    "wg_handshake_age_s": f"time() - opnsense_wireguard_peer_last_handshake_seconds{{{TUNNEL_SELECTOR}}}",
    "speedtest_down_bps": "speedtest_download_bits_per_second",
    "speedtest_up_bps": "speedtest_upload_bits_per_second",
    "speedtest_ping_ms": "speedtest_ping_latency_milliseconds",
}
# The label that tells the series of one query apart ("" = a single series).
SERIES_LABEL = {"smokeping_median_s": "target", "smokeping_loss_ratio": "target"}

LOKI_QUERIES = {
    "dpinger": '{job="opnsense", program="dpinger"}',
    "wan_kernel": f'{{job="opnsense", program="kernel"}} |~ "{WAN_IF}"',
    "dhclient": '{job="opnsense", program="dhclient"}',
    "wan_events": '{job="opnsense", program="opnsense"} |~ "rc.newwanip|rc.linkup|rc.bootup"',
    "watchdog": '{job="opnsense", program="wg-vps-watchdog"}',
    "isp_trace": '{job="opnsense", program="isp-trace"}',
}

RE_MONITOR = re.compile(r"MONITOR: (\S+) \(Addr: \S+ Alarm: (\w+) -> (\w+) RTT: ([\d.]+) ms RTTd: [\d.]+ ms Loss: ([\d.]+) %\)")
RE_SENDTO = re.compile(r"sendto error")
RE_LINK = re.compile(rf"{WAN_IF}: link state changed to (UP|DOWN)")
RE_ARP_MOVE = re.compile(rf"arp: (\S+) moved from (\S+) to (\S+) on {WAN_IF}")
RE_BOUND = re.compile(r"bound to (\S+) -- renewal")
RE_NEWWANIP = re.compile(r"rc\.newwanip: IP renewal starting \(new: ([^,]*), old: ([^,]*),")
RE_BOOT = re.compile(r"rc\.bootup:")
RE_FALLBACK = re.compile(r"^192\.168\.100\.")  # the modem's own lease when it has no ISP sync
RE_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
RE_WATCHDOG_OUTCOME = re.compile(r"^(healed by|NOT healed|tunnel came back by itself)")
RE_WATCHDOG_AGE = re.compile(r"handshake (\d+)s old")
# Lines that are evidence one by one; every other line repeated more than 3 times is summarised.
RE_NEVER_COLLAPSE = re.compile(r"MONITOR:|link state changed|arp: |IP renewal|healed|came back by itself|capturing evidence")


# ---------------------------------------------------------------- data sources

def http_json(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.load(r)


def prom_range(query, start, end):
    """{series_key: [(ts, value)]} at STEP resolution, split in 7-day chunks (11k point limit)."""
    out = {}
    s = start
    while s < end:
        e = min(end, s + 7 * 86400)
        q = urllib.parse.urlencode({"query": query, "start": s, "end": e, "step": STEP})
        res = http_json(f"{PROM_URL}/api/v1/query_range?{q}")["data"]["result"]
        for series in res:
            key = json.dumps({k: v for k, v in series["metric"].items() if k in ("target", "peer_name", "name")},
                             sort_keys=True)
            out.setdefault(key, []).extend((int(t), float(v)) for t, v in series["values"])
        s = e + STEP
    return out


def loki_range(query, start, end):
    """[(ts_ns, line)], forward, paginated past Loki's 5000-line limit."""
    rows = []
    cursor = start * 10**9
    while True:
        q = urllib.parse.urlencode({"query": query, "start": cursor, "end": end * 10**9,
                                    "limit": 5000, "direction": "forward"})
        res = http_json(f"{LOKI_URL}/loki/api/v1/query_range?{q}")["data"]["result"]
        batch = sorted((int(t), line) for stream in res for t, line in stream["values"])
        rows.extend(batch)
        if len(batch) < 5000:
            return rows
        cursor = batch[-1][0] + 1


def load_live(start, end):
    prom = {name: prom_range(q, start, end) for name, q in PROM_QUERIES.items()}
    logs = {name: loki_range(q, start, end) for name, q in LOKI_QUERIES.items()}
    return prom, logs


def load_files(directory):
    prom, logs = {}, {}
    for name in PROM_QUERIES:
        path = os.path.join(directory, f"prom-{name}.json")
        if os.path.exists(path):
            with open(path) as f:
                prom[name] = {k: [(int(t), float(v)) for t, v in pts] for k, pts in json.load(f).items()}
    for name in LOKI_QUERIES:
        path = os.path.join(directory, f"loki-{name}.jsonl")
        rows = []
        if os.path.exists(path):
            with open(path) as f:
                for line in f:
                    r = json.loads(line)
                    rows.append((r["ts_ns"], r["line"]))
        logs[name] = sorted(rows)
    return prom, logs


# ---------------------------------------------------------------- normalising

class Series:
    """Sorted (minute, value) points with lookups by minute and by window."""

    def __init__(self, points):
        # query_range steps are aligned to the query start, not the minute: snap them. v == v drops NaN.
        pts = sorted({minute(t): v for t, v in points if v == v}.items())
        self.ts = [t for t, _ in pts]
        self.v = [v for _, v in pts]

    def at(self, t):
        i = bisect.bisect_left(self.ts, t)
        return self.v[i] if i < len(self.ts) and self.ts[i] == t else None

    def window(self, a, b):
        i, j = bisect.bisect_left(self.ts, a), bisect.bisect_right(self.ts, b)
        return list(zip(self.ts[i:j], self.v[i:j]))


def series_by_label(prom, name):
    label = SERIES_LABEL.get(name)
    out = {}
    for key, pts in prom.get(name, {}).items():
        lab = json.loads(key).get(label, "") if label else ""
        out[lab] = Series(out[lab].window(0, 2**40) + pts if lab in out else pts)
    return out


def single(prom, name):
    return series_by_label(prom, name).get("", Series([]))


def minute(t):
    return int(t) // STEP * STEP


# ---------------------------------------------------------------- detection

def dpinger_intervals(rows, end):
    """Alarm intervals [(start_s, end_s, kind, worst_loss, worst_rtt, transitions)] from dpinger lines."""
    out, cur = [], None
    for ts_ns, line in rows:
        t = ts_ns / 1e9
        m = RE_MONITOR.search(line)
        if m and m.group(1) == GATEWAY:
            _, old, new, rtt, loss = m.groups()
            rtt, loss = float(rtt), float(loss)
            if new != "none":
                if cur is None:
                    cur = [t, None, new, loss, rtt, 1]
                else:
                    cur[2] = max(cur[2], new, key=SEVERITY.get)
                    cur[3], cur[4], cur[5] = max(cur[3], loss), max(cur[4], rtt), cur[5] + 1
            elif cur is not None:
                cur[1] = t
                cur[3], cur[4] = max(cur[3], loss), max(cur[4], rtt)
                out.append(tuple(cur))
                cur = None
        elif RE_SENDTO.search(line):
            if cur is None:
                cur = [t, None, "down", 100.0, 0.0, 0]
            cur[2] = "down"
    if cur is not None:
        cur[1] = end
        out.append(tuple(cur))
    return out


def link_down_intervals(rows, end):
    out, down_at = [], None
    for ts_ns, line in rows:
        m = RE_LINK.search(line)
        if not m:
            continue
        t = ts_ns / 1e9
        if m.group(1) == "DOWN" and down_at is None:
            down_at = t
        elif m.group(1) == "UP" and down_at is not None:
            out.append((down_at, t))
            down_at = None
    if down_at is not None:
        out.append((down_at, end))
    return out


def boot_times(rows):
    """OPNsense boots (kernel re-probing the WAN NIC): link flaps around them are local, not the ISP."""
    return sorted({ts_ns // 10**9 for ts_ns, line in rows if line.startswith("[1] ")})


def degraded_minutes(prom, start, end):
    """{minute: (kind, worst_loss, worst_rtt)} from Prometheus, with the alert thresholds."""
    status, loss, rtt = single(prom, "gw_status"), single(prom, "gw_loss"), single(prom, "gw_rtt")
    median = series_by_label(prom, "smokeping_median_s")
    out = {}
    for m in range(minute(start), end, STEP):
        s, l, r = status.at(m), loss.at(m), rtt.at(m)
        kind = None
        if s == 0 or (l is not None and l >= 100):
            kind = "down"
        elif l is not None and l > LOSS_PCT:
            kind = "loss"
        elif r is not None and r > RTT_MS:
            kind = "delay"
        else:
            # Internet latency only counts when the LAN target is fine; else the cluster is the problem.
            inet = [median[t].at(m) for t in ("cloudflare", "google") if t in median]
            lan = median["opnsense"].at(m) if "opnsense" in median else None
            if any(x is not None and x > SMOKEPING_MEDIAN_S for x in inet) and lan is not None \
                    and lan <= SMOKEPING_MEDIAN_S:
                kind = "latency"
        if kind:
            out[m] = (kind, l, r)
    return out


def build_incidents(prom, logs, start, end):
    dp = dpinger_intervals(logs.get("dpinger", []), end)
    boots = boot_times(logs.get("wan_kernel", []))
    links = [(a, b) for a, b in link_down_intervals(logs.get("wan_kernel", []), end)
             if not any(abs(a - bt) < 120 for bt in boots)]
    minutes = degraded_minutes(prom, start, end)

    # Spans: (start_s, end_s, kind, worst_loss, worst_rtt, alarm_count, exact)
    spans = [(m, m + STEP, k, l, r, 0, False) for m, (k, l, r) in minutes.items()]
    spans += [(a, b, k, l, r, n, True) for a, b, k, l, r, n in dp]
    spans += [(a, b, "down", 100.0, None, 0, True) for a, b in links]
    spans.sort()

    incidents = []
    for a, b, k, l, r, n, exact in spans:
        cur = incidents[-1] if incidents else None
        if cur and a - cur["ended_at"] <= MERGE_GAP_S:
            cur["ended_at"] = max(cur["ended_at"], b)
            cur["kind"] = max(cur["kind"], k, key=SEVERITY.get)
            cur["worst_loss_pct"] = max(filter(None, [cur["worst_loss_pct"], l]), default=None)
            cur["worst_rtt_ms"] = max(filter(None, [cur["worst_rtt_ms"], r]), default=None)
            cur["alarm_count"] += n
        else:
            cur = {"started_at": a, "ended_at": b, "kind": k, "worst_loss_pct": l,
                   "worst_rtt_ms": r, "alarm_count": n, "exact_end": None}
            incidents.append(cur)
        if exact:
            cur["exact_end"] = max(cur["exact_end"] or 0, b)
    for inc in incidents:
        inc["degraded_minutes"] = sum(1 for m in minutes if inc["started_at"] - STEP < m <= inc["ended_at"])
        # A scrape still shows the alarm for up to two minutes after dpinger cleared it: the log time wins.
        if inc["exact_end"] and inc["ended_at"] - inc["exact_end"] <= 2 * STEP:
            inc["ended_at"] = inc["exact_end"]
        del inc["exact_end"]
    # A latency blip of a minute or two is usually the cluster; the alert itself waits 15 min.
    incidents = [i for i in incidents if i["kind"] != "latency" or i["degraded_minutes"] >= LATENCY_MIN_MINUTES]
    for inc in incidents:
        enrich(inc, prom, logs, links, end)
    return incidents


def enrich(inc, prom, logs, links, end):
    a, b = inc["started_at"], inc["ended_at"]
    pad = 15 * 60
    inc["wan_link_down"] = any(la < b + pad and lb > a - pad for la, lb in links)

    mac = [RE_ARP_MOVE.search(line) for ts, line in logs.get("wan_kernel", []) if a - pad <= ts / 1e9 <= b + pad]
    mac = [m for m in mac if m]
    inc["isp_mac_change"] = f"{mac[0].group(2)} -> {mac[-1].group(3)}" if mac else None

    # Public IP before/after from rc.newwanip, plus the modem's fallback lease (no ISP sync).
    changes = [RE_NEWWANIP.search(line) for ts, line in logs.get("wan_events", []) if a - pad <= ts / 1e9 <= b + pad]
    changes = [m for m in changes if m]
    public = [ip for m in changes for ip in (m.group(2), m.group(1)) if ip and not RE_FALLBACK.match(ip)]
    inc["public_ip_before"] = public[0] if public else None
    inc["public_ip_after"] = public[-1] if len(set(public)) > 1 else None
    leases = [RE_BOUND.search(line) for ts, line in logs.get("dhclient", []) if a - pad <= ts / 1e9 <= b + pad]
    inc["modem_fallback_lease"] = any(m and RE_FALLBACK.match(m.group(1)) for m in leases)

    # The tunnel to the VPS: down while the handshake is older than TUNNEL_STALE_S.
    wg = single(prom, "wg_handshake_age_s")
    stale = False
    restored = None
    for t, age in wg.window(minute(a) - pad, min(end, b + 6 * 3600)):
        if not stale and t > b + pad:
            break
        if age > TUNNEL_STALE_S:
            stale = True
        elif stale:
            # Only a fresh handshake confirms recovery, even if scrapes went missing.
            restored = t - age
            break
    watchdog = [(ts / 1e9, line) for ts, line in logs.get("watchdog", [])
                if a - pad <= ts / 1e9 <= (restored or b) + pad]
    outcomes = [(t, line) for t, line in watchdog if RE_WATCHDOG_OUTCOME.search(line)]
    if outcomes:
        t, line = outcomes[-1]
        hs = RE_WATCHDOG_AGE.search(line)
        if hs and not line.startswith("NOT"):
            restored = t - int(hs.group(1))  # the watchdog's own handshake age: to the second
    inc["tunnel_restored_at"] = restored
    inc["tunnel_watchdog_lines"] = len(watchdog)
    inc["tunnel_watchdog_result"] = outcomes[-1][1] if outcomes else None

    smoke = {}
    for name, key in (("smokeping_loss_ratio", "loss"), ("smokeping_median_s", "median_ms")):
        for target, s in series_by_label(prom, name).items():
            vals = [v for _, v in s.window(minute(a), b)]
            if vals:
                worst = max(vals)
                smoke.setdefault(target, {})[key] = round(worst * 1000, 1) if key == "median_ms" else round(worst, 3)
    inc["smokeping"] = smoke

    traces = [line for ts, line in logs.get("isp_trace", []) if a - pad <= ts / 1e9 <= b + pad]
    inc["trace_summary"] = "\n".join(traces[-20:]) if traces else None

    lines = []
    for src in ("dpinger", "wan_kernel", "dhclient", "wan_events", "watchdog", "isp_trace"):
        for ts, line in logs.get(src, []):
            if a - pad <= ts / 1e9 <= b + pad and keep_line(src, line):
                lines.append((ts, src, line))
    lines = collapse_repeats(sorted(lines))
    if len(lines) > 300:
        lines = lines[:150] + [(lines[150][0], "collector", f"... {len(lines) - 300} lines cut ...")] + lines[-150:]
    inc["source_lines"] = [{"t": iso(ts / 1e9), "src": src, "line": line} for ts, src, line in lines]


def collapse_repeats(lines):
    """Keep the first and last of each line repeated more than 3 times, with a count between them.

    dpinger logs `sendto error` every few seconds while the WAN is down, and the modem's fallback
    lease renews every 30 s: left alone they push the link-down and lease lines out of the 300 cap.
    """
    def key(src, line):
        return src, re.sub(r"\d+", "#", line), tuple(RE_IPV4.findall(line))

    groups = {}
    for i, (ts, src, line) in enumerate(lines):
        if not RE_NEVER_COLLAPSE.search(line):
            groups.setdefault(key(src, line), []).append(i)
    drop, notes = set(), []
    for idx in groups.values():
        if len(idx) > 3:
            drop.update(idx[1:-1])
            first, last = lines[idx[0]][0], lines[idx[-1]][0]
            notes.append((first + 1, "collector", f"... {len(idx) - 2} more like the line above until "
                                                  f"{local(last / 1e9)[11:]} ..."))
    return sorted([ln for i, ln in enumerate(lines) if i not in drop] + notes)


def keep_line(src, line):
    if src == "wan_events":
        return bool(re.search(r"IP renewal|killing states|DEVD: Ethernet \w+ event for wan|setting inet default route", line))
    if src == "dhclient":
        return "bound to" in line or "FAIL" in line or "EXPIRE" in line
    if src == "dpinger":
        return "MONITOR:" in line or "sendto error" in line
    return True


def build_daily(prom, incidents, day_start, day_end):
    minutes = degraded_minutes(prom, day_start, day_end)
    status = single(prom, "gw_status")
    counts = {k: 0 for k in SEVERITY}
    for k, _, _ in minutes.values():
        counts[k] += 1
    no_data = sum(1 for m in range(day_start, day_end, STEP) if status.at(m) is None)
    day_inc = [i for i in incidents if day_start <= i["started_at"] < day_end]

    def speed(name, scale):
        vals = sorted(v / scale for _, v in single(prom, name).window(day_start, day_end))
        # The exporter repeats the last result every scrape: keep one value per test.
        dedup = [v for i, v in enumerate(vals) if i == 0 or v != vals[i - 1]]
        if not dedup:
            return None, None, None
        return round(dedup[0], 1), round(dedup[len(dedup) // 2], 1), len(dedup)

    down_min, down_med, n_tests = speed("speedtest_down_bps", 1e6)
    up_min, up_med, _ = speed("speedtest_up_bps", 1e6)
    _, ping_med, _ = speed("speedtest_ping_ms", 1)
    return {
        "day": dt.datetime.fromtimestamp(day_start, TZ).date().isoformat(),
        "minutes_down": counts["down"], "minutes_loss": counts["loss"], "minutes_delay": counts["delay"],
        "minutes_latency": counts["latency"], "minutes_no_data": no_data,
        "incidents": len(day_inc), "alarm_count": sum(i["alarm_count"] for i in day_inc),
        "speedtests": n_tests, "down_min_mbps": down_min, "down_median_mbps": down_med,
        "up_min_mbps": up_min, "up_median_mbps": up_med, "ping_median_ms": ping_med,
    }


# ---------------------------------------------------------------- output

def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


def local(t):
    return dt.datetime.fromtimestamp(t, TZ).strftime("%Y-%m-%d %H:%M:%S")


def sql_lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(round(v, 3)) if isinstance(v, float) else str(v)
    return "'" + str(v).replace("'", "''") + "'"


SCHEMA = """
CREATE TABLE IF NOT EXISTS isp_incident (
  started_at timestamptz PRIMARY KEY,
  ended_at timestamptz NOT NULL,
  duration_s integer NOT NULL,
  kind text NOT NULL,
  degraded_minutes integer NOT NULL,
  alarm_count integer NOT NULL,
  worst_loss_pct real,
  worst_rtt_ms real,
  wan_link_down boolean NOT NULL,
  modem_fallback_lease boolean NOT NULL,
  isp_mac_change text,
  public_ip_before text,
  public_ip_after text,
  tunnel_restored_at timestamptz,
  tunnel_watchdog_lines integer NOT NULL,
  smokeping jsonb NOT NULL,
  trace_summary text,
  source_lines jsonb NOT NULL,
  note text,
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE isp_incident ADD COLUMN IF NOT EXISTS tunnel_watchdog_result text;
CREATE TABLE IF NOT EXISTS isp_daily (
  day date PRIMARY KEY,
  minutes_down integer NOT NULL,
  minutes_loss integer NOT NULL,
  minutes_delay integer NOT NULL,
  minutes_latency integer NOT NULL,
  minutes_no_data integer NOT NULL,
  incidents integer NOT NULL,
  alarm_count integer NOT NULL,
  speedtests integer,
  down_min_mbps real,
  down_median_mbps real,
  up_min_mbps real,
  up_median_mbps real,
  ping_median_ms real,
  updated_at timestamptz NOT NULL DEFAULT now()
);
"""

INC_COLS = ["started_at", "ended_at", "duration_s", "kind", "degraded_minutes", "alarm_count", "worst_loss_pct",
            "worst_rtt_ms", "wan_link_down", "modem_fallback_lease", "isp_mac_change", "public_ip_before",
            "public_ip_after", "tunnel_restored_at", "tunnel_watchdog_lines", "tunnel_watchdog_result", "smokeping",
            "trace_summary", "source_lines"]
DAILY_COLS = ["day", "minutes_down", "minutes_loss", "minutes_delay", "minutes_latency", "minutes_no_data",
              "incidents", "alarm_count", "speedtests", "down_min_mbps", "down_median_mbps", "up_min_mbps",
              "up_median_mbps", "ping_median_ms"]


def to_sql(incidents, daily, win_start, win_end):
    out = [SCHEMA, "BEGIN;"]
    keep = ", ".join(sql_lit(iso(i["started_at"])) for i in incidents) or "NULL"
    # Re-detection can move an incident's start; drop the stale rows of the window, keep notes on the rest.
    out.append(f"DELETE FROM isp_incident WHERE started_at >= {sql_lit(iso(win_start))} "
               f"AND started_at < {sql_lit(iso(win_end))} AND started_at NOT IN ({keep}) AND note IS NULL;")
    for i in incidents:
        row = dict(i, started_at=iso(i["started_at"]), ended_at=iso(i["ended_at"]),
                   duration_s=round(i["ended_at"] - i["started_at"]),
                   tunnel_restored_at=iso(i["tunnel_restored_at"]) if i["tunnel_restored_at"] else None,
                   smokeping=json.dumps(i["smokeping"], sort_keys=True), source_lines=json.dumps(i["source_lines"]))
        vals = []
        for c in INC_COLS:
            lit = sql_lit(row[c])
            if c in ("smokeping", "source_lines"):
                lit += "::jsonb"
            vals.append(lit)
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in INC_COLS[1:])
        out.append(f"INSERT INTO isp_incident ({', '.join(INC_COLS)}) VALUES ({', '.join(vals)}) "
                   f"ON CONFLICT (started_at) DO UPDATE SET {sets}, updated_at = now();")
    for d in daily:
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in DAILY_COLS[1:])
        out.append(f"INSERT INTO isp_daily ({', '.join(DAILY_COLS)}) VALUES "
                   f"({', '.join(sql_lit(d[c]) for c in DAILY_COLS)}) "
                   f"ON CONFLICT (day) DO UPDATE SET {sets}, updated_at = now();")
    out.append("COMMIT;")
    return "\n".join(out) + "\n"


def report(incidents, daily, mask):
    def m(s):
        if not s or not mask:
            return s
        return RE_IPV4.sub(lambda x: x.group(0) if RE_FALLBACK.match(x.group(0)) or x.group(0) == "1.1.1.1"
                           else "x.x.x.x", s)
    print(f"{len(incidents)} incidents")
    for i in incidents:
        dur = i["ended_at"] - i["started_at"]
        flags = []
        if i["wan_link_down"]:
            flags.append("WAN link down")
        if i["modem_fallback_lease"]:
            flags.append("modem fallback lease")
        if i["isp_mac_change"]:
            flags.append(f"ISP MAC change {i['isp_mac_change']}")
        if i["public_ip_after"]:
            flags.append(f"public IP {m(i['public_ip_before'])} -> {m(i['public_ip_after'])}")
        if i["tunnel_restored_at"]:
            flags.append(f"tunnel down until {local(i['tunnel_restored_at'])[11:]}")
        if i["tunnel_watchdog_result"]:
            flags.append(f"watchdog: {i['tunnel_watchdog_result']}")
        loss = f"{i['worst_loss_pct']:.0f}%" if i["worst_loss_pct"] is not None else "-"
        rtt = f"{i['worst_rtt_ms']:.0f}ms" if i["worst_rtt_ms"] is not None else "-"
        print(f"  {local(i['started_at'])} -> {local(i['ended_at'])[11:]}  {dur / 60:6.1f} min  {i['kind']:7} "
              f"alarms={i['alarm_count']:<3} bad_min={i['degraded_minutes']:<4} loss={loss:5} rtt={rtt:6} "
              f"{'; '.join(flags)}")
    print("daily")
    for d in daily:
        print("  " + "  ".join(f"{k}={d[k]}" for k in DAILY_COLS))


# ---------------------------------------------------------------- main

def local_midnight(date):
    return int(dt.datetime.combine(date, dt.time(), TZ).timestamp())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=int(os.environ.get("DAYS", "1")),
                    help="local days to cover, ending yesterday (default 1, env DAYS)")
    ap.add_argument("--from-files", metavar="DIR", help="read a raw-evidence dump instead of Prometheus/Loki")
    ap.add_argument("--out", default=os.environ.get("OUT", "-"), help="SQL output file (default stdout)")
    ap.add_argument("--report", action="store_true", help="print the incident list instead of SQL")
    ap.add_argument("--mask", action="store_true", help="mask public IPs in --report")
    args = ap.parse_args()

    now = int(dt.datetime.now(TZ).timestamp())
    if args.from_files:
        prom, logs = load_files(args.from_files)
        ts = [t for s in prom.values() for pts in s.values() for t, _ in pts]
        first = dt.datetime.fromtimestamp(min(ts), TZ).date()
        last = dt.datetime.fromtimestamp(max(ts), TZ).date()
        days = [first + dt.timedelta(n) for n in range((last - first).days + 1)]
        end = max(ts) + STEP
    else:
        today = dt.datetime.now(TZ).date()
        days = [today - dt.timedelta(n) for n in range(args.days, 0, -1)]
        end = now
        prom, logs = load_live(local_midnight(days[0]) - LOOKBACK_S, end)

    win_start, win_end = local_midnight(days[0]), local_midnight(days[-1] + dt.timedelta(1))
    incidents = [i for i in build_incidents(prom, logs, win_start - LOOKBACK_S, end)
                 if win_start <= i["started_at"] < win_end]
    daily = [build_daily(prom, incidents, local_midnight(d), local_midnight(d + dt.timedelta(1))) for d in days]

    if args.report:
        report(incidents, daily, args.mask)
        return
    sql = to_sql(incidents, daily, win_start, win_end)
    if args.out == "-":
        sys.stdout.write(sql)
    else:
        with open(args.out, "w") as f:
            f.write(sql)
        print(f"{len(incidents)} incidents, {len(daily)} days -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
