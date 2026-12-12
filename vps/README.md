# VPS Infrastructure as Code

This directory contains Ansible automation for VPS management.

## Playbooks

### Bootstrap a blank server
Run the **VPS Bootstrap** workflow once. It connects over public SSH and creates the users,
moves SSH to its final port, and installs Docker and the WireGuard tunnel. Everything after
that goes through the tunnel with the deploy workflow. Run the first deploy twice: Traefik
registers its CrowdSec key on the second run, once the engine exists.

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
