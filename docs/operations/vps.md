# VPS

The VPS is the public entry point: Traefik terminates TLS and sends traffic through a WireGuard
tunnel to the external gateway. Everything on it is managed by Ansible in `vps/ansible/`.
Fields the workflows read are in [VPS Secrets](vps-secrets.md).

There are two servers, `vps1` and `vps2`. Public DNS points at the one with `vps_live: true` in
`vps/ansible/inventory.yml`.

## Workflows

| Workflow | Runs | Playbook |
|---|---|---|
| Deploy VPS Traefik Configuration | on push to the deployed roles, or by hand | `reverse-proxy.yml` |
| VPS Weekly Maintenance | Tuesdays 04:00 UTC, or by hand | `maintenance.yml`: upgrade, reboot if needed, verify |
| VPS Provision | by hand | `bootstrap.yml`, then deploy, maintenance and `verify.yml` |

A role only reaches the server if `reverse-proxy.yml` includes it.

## Provision a blank server
Run the **VPS Provision** workflow once. In one run it bootstraps over public SSH (users, SSH
port, fixed host key, Docker, WireGuard), waits for the tunnel, deploys, upgrades and reboots,
and verifies the result (`verify.yml`). After a failure, run it again: a server that already
answers over the tunnel skips the bootstrap.

Before the run, once per server:
- `vps/new-host-secrets.sh` stores the host key and the admin password hash in 1Password
- The WireGuard peer, interface and rules for the server exist on OPNsense

Before each run: reinstall the server in the provider's panel with both SSH keys selected
(the personal one and CI's public key).

## Run by hand

```bash
cd vps/ansible
export VPS_TARGET=vps1
ansible-playbook reverse-proxy.yml -i inventory.yml --check --diff
```

Leave out `--check --diff` to deploy. The workflow also supplies the secrets as environment
variables, so the workflow's dry run is usually easier.

## Traefik logs

Traefik's own log and its access log are in different places:

```bash
sudo docker logs --since 10m traefik
sudo tail -n 50 /var/log/traefik/access.log
```

## Tracing

Traefik sends traces to Tempo over the tunnel, as service `vps-traefik`. The Tempo hostname is not
in public DNS: `extra_hosts` in the compose file resolves it, and Traefik refuses public requests
for it.

If the service graph is empty, check that Tempo is receiving traces:

```bash
kubectl logs -n observability statefulset/tempo --since=10m
```

Then look for traces from `vps-traefik` in Grafana. The graph lags the traces by about 30 seconds.

## CrowdSec

CrowdSec runs in the `crowdsec` container. Two bouncers ask it for decisions: the Traefik plugin
(`vps-traefik-main`) and a firewall bouncer on the host. The plugin runs first in Traefik's
middleware chain, but Traefik cannot apply it to UDP routes such as Minecraft.

These bans are separate from the CrowdSec in the cluster. Look them up on the VPS:

```bash
sudo docker exec crowdsec cscli decisions list
sudo docker exec crowdsec cscli alerts list
sudo docker exec crowdsec cscli bouncers list
```

To lift a ban, replace the example address:

```bash
sudo docker exec crowdsec cscli decisions delete --ip 192.0.2.1
```

**Turn it off:** set `VPS_CROWDSEC_ENABLED` to `false` in 1Password and run the deploy workflow.
That removes the Traefik plugin but does not stop the container or the firewall bouncer. To turn off
only the request inspection (AppSec), set `traefik_crowdsec_appsec_enabled: false` in the Traefik
role.

**Replace the Traefik bouncer key** (from the playbook, not tested): put the new key in 1Password
first, delete `vps-traefik-main` with `cscli bouncers delete`, then run the deploy workflow. It
registers the bouncer with the key from 1Password. Entries named `vps-traefik-main@<address>` are
created by CrowdSec itself and are harmless. Don't delete `vps-traefik-main` for any other reason.
