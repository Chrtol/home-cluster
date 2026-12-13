# 1Password Secrets Configuration

This document lists all the 1Password secrets required for VPS deployment via GitHub Actions.

## Required 1Password Vaults and Items

### 1. VPS Access (Vault: `Lab`, Item: `vps-wireguard`)
- `VPS_IP` - VPS server IP address
- `VPS_SSH_PORT` - SSH port (default: 22)
- `VPS_SSH_PRIVATE_KEY` - SSH private key for VPS access
- `VPS_SSH_USER` - SSH username
- `VPS_WIREGUARD_PRIVATE_KEY` - VPS end of the WireGuard tunnel
- `VPS_WG_HOME_PUBLIC_KEY` - OPNsense peer's public key
- `VPS_WG_HOME_PRESHARED_KEY` - WireGuard pre-shared key (`wg genpsk`); must match the OPNsense peer's "Pre-shared key". The field must exist before the workflow runs, or the secrets step fails
- `VPS_WG_SSH_CLIENTS` - Comma-separated home CIDRs allowed to SSH over the tunnel

The second server (`vps2`) uses the same fields with the prefix `VPS_2_`, e.g. `VPS_2_SSH_PORT`
and `VPS_2_WIREGUARD_PRIVATE_KEY`, in its own item, `vps-2-wireguard`.

Read only by the provision workflow, and written by `vps/new-host-secrets.sh`:
- `VPS_2_SSH_HOST_PRIVATE_KEY` - ed25519 host key the bootstrap installs, so a reinstall keeps the same host key
- `VPS_2_SSH_HOST_KEY` - its public half (`ssh-ed25519 AAAA…`), pinned by every workflow
- `VPS_2_ADMIN_PASSWORD_HASH` - SHA-512 or yescrypt crypt hash of the admin user's password (sudo and the provider console); the script derives it from `VPS_2_PASSWORD`
- `VPS_2_PASSWORD` - the admin user's password, entered by hand; no workflow reads it

### Certificate (Vault: `Lab`, Item: `cloudflare`)
- `CLOUDFLARE_VPS_CERTBOT_API_TOKEN` - API token with Zone:Read and DNS:Edit on the domain. The field must exist before the deploy workflow runs, for either server

### 2. Traefik Proxy Configuration (Vault: `Lab`, Item: `vps-proxy`)

#### Required Fields:
- `VPS_PROXY_DOMAIN` - Your domain name
- `VPS_ENVOY_GATEWAY_IP` - Envoy gateway IP

#### OpenTelemetry Fields:
- `VPS_OTEL_ENDPOINT` - OpenTelemetry collector endpoint
- `VPS_OTEL_SERVICE_NAME` - Service name for traces (default: vps-traefik)
- `VPS_OTEL_SAMPLE_RATE` - Sampling rate 0.0-1.0 (default: 0.75)

#### Authentik Fields (optional):
- `VPS_AUTHENTIK_ENABLED` - Enable Authentik forward auth (true/false, default: false)
- `VPS_AUTHENTIK_DOMAIN` - Authentik instance domain (default: authentik.${VPS_PROXY_DOMAIN})

#### CrowdSec Fields (optional):
- `VPS_CROWDSEC_ENABLED` - Enable CrowdSec protection (true/false, default: true)
- `VPS_CROWDSEC_LAPI_HOST` - CrowdSec LAPI host:port (default: 127.0.0.1:8080)
- `VPS_CROWDSEC_LOG_LEVEL` - CrowdSec plugin log level (default: INFO)

#### Feature Toggles:
- `VPS_ENABLE_ECHO_TEST` - Enable echo test endpoint (true/false, default: true)
- `VPS_ENABLE_METRICS` - Expose node-exporter (9100) and Traefik metrics (8082) to the cluster over WireGuard; no credentials (true/false, default: true)

#### Dead-man's-switch Watcher (out-of-cluster monitoring backstop):
The cluster's only real alert path (n8n webhook) routes through Envoy Gateway ingress, so
ingress/cluster outages take out alerting itself — alerts only fire once the outage ends. This
watcher runs on the VPS (independent failure domain): Alertmanager's Watchdog alert pings it every
~2.5m; if pings stop for longer than the grace period, the VPS notifies via Pushover directly.
- `VPS_DEADMAN_ENABLED` - Enable the watcher + its Traefik route (true/false, default: false)
- `VPS_DEADMAN_PING_TOKEN` - Secret path token for the ping URL `/ping/<token>` (generate with `openssl rand -hex 24`)
- `VPS_DEADMAN_GRACE_SECONDS` - Seconds without a ping before alerting (600 = 10 min; role default is 600 if unset)
- `VPS_DEADMAN_PUSHOVER_TOKEN` - Pushover application/API token (egress to api.pushover.net)
- `VPS_DEADMAN_PUSHOVER_USER` - Pushover user/group key

> All five fields must exist in `Lab/vps-proxy` — `load-secrets-action` fails the CI run on any
> missing `op://` reference.

Ping endpoint is served locally by the VPS at `https://deadman.${VPS_PROXY_DOMAIN}/ping/<token>`.
Set the cluster's 1Password `alertmanager.ALERTMANAGER_HEARTBEAT_URL` field to this URL so the
Alertmanager `heartbeat` receiver pings it.

### 3. Trivy Security Scanner (Vault: `Lab`, Item: `trivy-server`)
- `TRIVY_SERVER_TOKEN` - Authentication token for Trivy server (generate with `openssl rand -hex 32`)

The Trivy server URL is derived from your domain: `https://trivy.${SECRET_DOMAIN}`

### 4. CrowdSec Bouncer API Key (Vault: `Lab`, Item: `crowdsec`)
**This item must be created after setting up the CrowdSec bouncer on the VPS**

#### Required Field:
- `CROWDSEC_VPS_TRAEFIK_BOUNCER_API_KEY` - The bouncer API key from `sudo cscli bouncers add vps-traefik-main`

## GitHub Secrets

Only one secret needs to be configured in GitHub:
- `OP_SERVICE_ACCOUNT_TOKEN` - 1Password service account token for accessing the vaults

## Creating 1Password Items via CLI

```bash
# Install 1Password CLI
# https://developer.1password.com/docs/cli/get-started/

# Login
op signin

# Create or update vps-proxy item
op item edit "vps-proxy" --vault="Lab" \
  "VPS_PROXY_DOMAIN[text]={your domain}" \
  "VPS_ENVOY_GATEWAY_IP[text]={your IP}" \
  "VPS_OTEL_ENDPOINT[text]=tempo-otlp.{domain}:443" \
  "VPS_OTEL_SERVICE_NAME[text]=vps-traefik" \
  "VPS_OTEL_SAMPLE_RATE[text]=0.75" \
  "VPS_AUTHENTIK_ENABLED[text]=false" \
  "VPS_AUTHENTIK_DOMAIN[text]=authentik.{domain}" \
  "VPS_ENABLE_ECHO_TEST[text]=true" \
  "VPS_ENABLE_METRICS[text]=true"

# Configure CrowdSec settings
op item edit "vps-proxy" --vault="Lab" \
  "VPS_CROWDSEC_ENABLED[text]=true" \
  "VPS_CROWDSEC_LAPI_HOST[text]=127.0.0.1:8080" \
  "VPS_CROWDSEC_LOG_LEVEL[text]=INFO"

# Create CrowdSec item and add bouncer key (after running `sudo cscli bouncers add vps-traefik-main`)
op item create --vault="Lab" --title="crowdsec" --category="API Credential" \
  "CROWDSEC_VPS_TRAEFIK_BOUNCER_API_KEY[text]=YOUR_BOUNCER_API_KEY_HERE"
```

## Security Notes

1. **Never commit secrets** to the repository
2. **Use 1Password references** in all Ansible playbooks
3. **Rotate SSH keys** regularly
4. **Limit API token permissions** to minimum required
5. **Use separate service accounts** for different environments

## Troubleshooting

### Secret not found
```
Error: op://Lab/vps-proxy/DOMAIN not found
```
Solution: Ensure the item exists in 1Password and the service account has access to the Lab vault.

### SSH connection fails
Check:
- VPS_IP is correct
- SSH key has proper permissions (600)
- VPS_SSH_PORT matches server configuration
- Firewall rules allow SSH access
