# Architecture

Only what the manifests don't show, or what you need when the cluster is down. This repo is public:
anything private belongs in Outline.

## Hardware

| Host | Model | CPU | RAM | Disks |
|---|---|---|---|---|
| lenovo1 | Lenovo ThinkCentre M910q | i7-7700T | 32 GB | 256 GB NVMe, 240 GB SATA SSD (Ceph) |
| lenovo2 | Lenovo ThinkCentre M910q | i7-7700T | 32 GB | 1 TB NVMe (system and Ceph) |
| dell1 | Dell OptiPlex Micro 7020 | i7-12700T | 64 GB | 512 GB NVMe, 1 TB NVMe |
| NAS | Aoostar WTR Pro | Intel N150 | 16 GB | 4x 12 TB HDD, 256 GB and 512 GB NVMe |
| Router | Topton N150 | Intel N150 | 8 GB | |

lenovo1, lenovo2 and dell1 run Proxmox. Each hosts one Talos VM with the same name, and every VM is
both a controller and a worker. The NAS runs TrueNAS and the router runs OPNsense.

## Addresses

Server network: `10.0.30.0/24`.

| Address | Used by |
|---|---|
| `.1` | OPNsense: gateway, DNS and BGP peer |
| `.10`, `.11`, `.12` | Proxmox: lenovo1, lenovo2, dell1 |
| `.20` to `.99` | Cilium load balancer pool, except `.50` and `.61` |
| `.43`, `.44` | Envoy Gateway: internal, external |
| `.50` | Kubernetes API |
| `.61` | Thread border router, an app on the NAS |
| `.100`, `.101`, `.102` | Talos: lenovo1, lenovo2, dell1 |
| `.200` to `.240` | DHCP |
| `.243` | NAS |

Cilium (AS 64514) announces load balancer addresses to OPNsense (AS 64513) over BGP.

## How traffic gets in

- **From home:** AdGuard Home on OPNsense resolves the name to a gateway. external-dns creates the
  records.
- **From the internet:** VPS with Traefik, then a WireGuard tunnel to OPNsense, then the external
  gateway.

Both use the same domain names.

## Traffic from the server network to the rest of the house

OPNsense blocks traffic from the server network to the other internal networks, the VPS tunnel and
itself, unless a rule allows it. An app that needs a new device there needs a rule on the Server
interface, above the block rule. Use the alias `cluster_node_ips` as the source, because pods leave
with their node's address. Blocked connections are in Loki, under `{job="opnsense",program="filterlog"}`.

## Matter and Thread

Home Assistant → `matter-server` → border router on the NAS → Thread devices.

- The nodes learn the route to the Thread devices from the border router. The Talos sysctl
  `accept_ra_rt_info_max_plen` allows that; without it every device is unreachable.
- `matter-server`'s volume holds the keys to all paired devices. Never run two copies of it: they would
  share one identity.
- Talos has no Bluetooth, so pairing goes through Home Assistant's Bluetooth proxies. Untested.

## How changes deploy

Flux follows the `deploy` branch, not `main`. After a push to `main` that changes `kubernetes/`,
the Flate workflow validates the whole tree and then moves `deploy` to that commit. Other pushes, such
as docs, NAS or VPS changes, leave `deploy` where it is, so it can be behind `main`. If validation fails, the cluster stays on the
last good commit and Discord gets a message. Never commit to `deploy` directly.

- **The failure wasn't your change** (a download failed, for example): re-run the failed jobs.
- **A new kind of custom resource fails with a missing schema:** schemas come from the running cluster.
  Push the operator first, run the Schemas workflow once its CRDs are installed, then push the resource.
- **Before an operator drops an API version**, check live objects with `--show-managed-fields` as well as
  the CRD's stored versions. Flux can still own fields through the old API even when Git and storage use
  the new one. This blocked a ClusterSecretStore dry run after an External Secrets upgrade. The fields
  were compatible, so the owner used a JSON patch that tested the manager and old version before
  replacing only that entry's `apiVersion`. Flux recovered on its next retry. Check the API version in
  Flux health checks too.
- **Emergency, or GitHub Actions is down:** commit on `main`, then push both branches. Flux deploys it
  right away, without validation:

  ```bash
  git push origin main main:deploy
  ```

  The next normal push goes through validation again.

### Retry and timeout defaults

The `cluster-apps` Kustomization in `kubernetes/flux/cluster/ks.yaml` patches shared defaults into the
Kustomizations it creates: timeout, retry interval, `cluster-secrets` substitution, and how Helm handles
failures.

- **The default wins over the app's own value.** To opt out, put a label on the app's Kustomization, under
  `metadata.labels`:

  | Label | Use it when the app |
  | --- | --- |
  | `flux-defaults/timeout: custom` | needs its own `timeout` |
  | `flux-defaults/substitute: custom` | needs its own `substituteFrom`, or must not be substituted |
  | `flux-defaults/patches: append` | sets its own `patches`; without the label they are lost |

- **A failed install is retried as an upgrade**, because the uninstall-and-retry method can loop forever on
  an app that starts slowly. A failed upgrade is rolled back and retried three times.
- **Moving another setting into the defaults takes two pushes.** Add the default first, wait until Flux has
  applied it, then remove the setting from the apps. In a single push, the apps can lose the setting before
  the default arrives.

## Where data lives

- **Ceph**, on the Proxmox hosts: app volumes and databases. It runs outside Kubernetes, so
  rebuilding the cluster does not touch it.
- **NAS**, over NFS: media, photos, S3 objects (Garage) and backups.

See [Backup and Restore](operations/backup-restore.md).

## Alerts

Alertmanager sends alerts through Chaski: everything to Discord, and critical ones to Pushover too.
Two paths avoid depending on the thing that failed:

- If Chaski is down or can't reach Discord, Alertmanager sends directly to Pushover.
- If the whole cluster or the home connection is down, a watcher on the VPS notices that the
  heartbeat has stopped and sends to Pushover.

Flux error events expire after five minutes even if reconciliation is still failing. Discord
groups them by namespace and skips the expiry notice. Check the resource's Ready condition
to confirm recovery. The separate 15-minute readiness alerts still send recovery notices.
