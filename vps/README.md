# VPS Infrastructure as Code

This directory contains Ansible automation for VPS management.

## Playbooks

### Provision a blank server
Run the **VPS Provision** workflow once. In one run it bootstraps over public SSH (users, SSH
port, fixed host key, Docker, WireGuard), waits for the tunnel, deploys, upgrades and reboots,
and verifies the result (`verify.yml`). After a failure, run it again: a server that already
answers over the tunnel skips the bootstrap.

Before the run, once per server:
- `vps/new-host-secrets.sh` stores the host key and the admin password hash in 1Password
- The WireGuard peer, interface and rules for the server exist on OPNsense

Before each run: reinstall the server in the provider's panel with both SSH keys selected
(the personal one and CI's public key).

### Traefik Reverse Proxy Only (GitOps)
```bash
ansible-playbook reverse-proxy.yml -i inventory.yml
```

Manages Traefik configuration declaratively. Triggered by GitHub Actions on push.

## Directory Structure

```
vps/
├── ansible/
│   ├── bootstrap.yml        # Blank server -> reachable over WireGuard
│   ├── reverse-proxy.yml    # Traefik GitOps playbook
│   ├── verify.yml           # Read-only checks of a deployed server
│   ├── inventory.yml        # Per-server settings; VPS_TARGET picks the server
│   └── roles/
│       ├── base/            # System configuration
│       ├── docker/          # Docker installation
│       ├── firewall/        # UFW rules
│       ├── certbot/         # Wildcard certificate (DNS-01)
│       ├── crowdsec/        # CrowdSec IDS
│       ├── traefik/         # Traefik reverse proxy
│       └── trivy/           # Trivy security scanner
```

## Deployment

### GitHub Actions (Recommended)
```bash
git push  # Automatically triggers reverse-proxy deployment
```

### Manual Dry Run
```bash
cd vps/ansible
export VPS_TARGET=vps1
ansible-playbook reverse-proxy.yml -i inventory.yml --check --diff
```

### Manual Deployment
```bash
cd vps/ansible
export VPS_TARGET=vps1
ansible-playbook reverse-proxy.yml -i inventory.yml
```

## Required Secrets

See `1PASSWORD_SECRETS.md` in the ansible directory for configuration.
