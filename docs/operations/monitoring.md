# Monitoring Setup

The setup steps that live outside this repo. Alerts and scrape targets are in the manifests under
`kubernetes/apps/observability/`.

## OPNsense exporter

It reads metrics through the OPNsense API with its own user, created under **System > Access > Users**.
Give that user only:

- all of **Status**
- `Diagnostics: Firewall: Sessions`
- `Diagnostics: Firewall: Statistics`
- `Diagnostics: Interfaces`
- `System: Firmware`, needed by the firmware metrics, their alerts and the daily update check. There is
  no narrower read-only version.

Don't grant the whole **Diagnostics** category: it includes Factory Default and Halt System. Apart from
`System: Firmware`, these names come from older notes and have not been checked against OPNsense.

The API key goes in the 1Password item `opnsense`: `OPNSENSE_EXPORTER_API_KEY`,
`OPNSENSE_EXPORTER_API_SECRET` and, optionally, `OPNSENSE_HOST`. OPNsense shows the secret only once.

If metrics are missing, test the key directly. A 403 means a missing privilege:

```bash
curl -k --user "$API_KEY:$API_SECRET" "https://$OPNSENSE_HOST/api/diagnostics/interface/getInterfaceStatistics"
curl -k --user "$API_KEY:$API_SECRET" "https://$OPNSENSE_HOST/api/routes/gateway/status"
curl -k --user "$API_KEY:$API_SECRET" -X POST -d '{}' "https://$OPNSENSE_HOST/api/core/firmware/status"
```

## Ceph

Ceph runs on the Proxmox hosts, so its metrics module is turned on there, once, from any of them:

```bash
ceph mgr module enable prometheus
ceph mgr services
```

The second command shows the address it listens on, port 9283. Only the active manager serves metrics
(`ceph mgr stat` shows which one), so all three hosts are listed as targets in
`exporters/pve/app/ceph-servicemonitor.yaml`.

## NAS exporters

node-exporter, process-exporter and smartctl-exporter run on TrueNAS as a custom app.
`scripts/truenas/setup-exporters.sh` deploys them and is safe to run again.

## Weekly NAS middleware restart

TrueNAS's `middlewared` leaks memory. Left alone for weeks, it used up the NAS's memory and took the
web UI down. A TrueNAS cron job restarts it on Sundays at 05:00 and reports to Discord.

`scripts/truenas/setup-cron.sh` installs the job and is safe to run again. The job is stored in the
TrueNAS config, so it survives upgrades.

The restart interrupts the web UI and API briefly. NFS keeps serving, but a replication or scrub that is
running can be interrupted.

## Sending traces to Tempo

Send OTLP to `tempo.observability.svc.cluster.local`: port 4317 for gRPC, 4318 for HTTP.
The port must match the protocol. An app that sends HTTP to 4317 loses every trace without logging an
error, so set `OTEL_EXPORTER_OTLP_PROTOCOL` explicitly.

Python, Node.js, .NET and Java apps can be instrumented without code changes, with pod annotations:

```yaml
instrumentation.opentelemetry.io/inject-python: "observability/python-instrumentation"
instrumentation.opentelemetry.io/container-names: "app"
```

The other languages use `inject-nodejs`, `inject-dotnet` and `inject-java`, with the matching name from
`opentelemetry/instrumentation/instrumentation.yaml`. A change there reaches an app only when its pod is
recreated.
