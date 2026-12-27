# VPS Secrets

The 1Password fields the VPS workflows read, all in the `Lab` vault. Every field a workflow lists must
exist, or its secrets step fails; this includes fields marked optional.

GitHub itself holds one secret, `OP_SERVICE_ACCOUNT_TOKEN`: a 1Password service account token with
access to `Lab`.

## Server access: `vps-wireguard`
- `VPS_IP` - VPS server IP address
- `VPS_SSH_PORT` - SSH port
- `VPS_SSH_PRIVATE_KEY` - SSH private key for VPS access
- `VPS_SSH_USER` - SSH username
- `VPS_WIREGUARD_PRIVATE_KEY` - VPS end of the WireGuard tunnel
- `VPS_WG_HOME_PUBLIC_KEY` - OPNsense peer's public key
- `VPS_WG_HOME_PRESHARED_KEY` - WireGuard pre-shared key (`wg genpsk`); must match the OPNsense peer's "Pre-shared key"
- `VPS_WG_SSH_CLIENTS` - Comma-separated home CIDRs allowed to SSH over the tunnel

The second server (`vps2`) uses the same fields with the prefix `VPS_2_`, e.g. `VPS_2_SSH_PORT`
and `VPS_2_WIREGUARD_PRIVATE_KEY`, in its own item, `vps-2-wireguard`.

`VPS_2_IPV6`, the public IPv6 address, is read only by the provision workflow.

Also for provisioning, and written by `vps/new-host-secrets.sh`:
- `VPS_2_SSH_HOST_PRIVATE_KEY` - ed25519 host key the bootstrap installs, so a reinstall keeps the same host key
- `VPS_2_SSH_HOST_KEY` - its public half (`ssh-ed25519 AAAA…`), pinned by every workflow
- `VPS_2_ADMIN_PASSWORD_HASH` - SHA-512 or yescrypt crypt hash of the admin user's password (sudo and the provider console); the script derives it from `VPS_2_PASSWORD`
- `VPS_2_PASSWORD` - the admin user's password, entered by hand; no workflow reads it

## Certificate: `cloudflare`
- `CLOUDFLARE_VPS_CERTBOT_API_TOKEN` - API token with Zone:Read and DNS:Edit on the domain

## Traefik: `vps-proxy`

### Required
- `VPS_PROXY_DOMAIN` - Your domain name
- `VPS_ENVOY_GATEWAY_IP` - external Envoy gateway, reached over WireGuard
- `VPS_MINECRAFT_LB_IP` - Minecraft load balancer IP; empty turns the UDP route off
- `VPS_SSL_CERT_PATH`, `VPS_SSL_KEY_PATH` - certificate and key paths on the server

### OpenTelemetry
- `VPS_OTEL_ENDPOINT` - Tempo's OTLP address, as `tempo-otlp.<domain>:443`
- `VPS_OTEL_SERVICE_NAME` - Service name for traces (default: vps-traefik)
- `VPS_OTEL_SAMPLE_RATE` - Sampling rate 0.0-1.0 (default: 0.75)

### Authentik (optional)
- `VPS_AUTHENTIK_ENABLED` - Enable Authentik forward auth (true/false, default: false)
- `VPS_AUTHENTIK_DOMAIN` - Authentik instance domain (default: authentik.${VPS_PROXY_DOMAIN})

### CrowdSec (optional)
- `VPS_CROWDSEC_ENABLED` - Enable CrowdSec protection (true/false, default: true)
- `VPS_CROWDSEC_LAPI_HOST` - CrowdSec LAPI host:port (default: 127.0.0.1:8080)
- `VPS_CROWDSEC_LOG_LEVEL` - CrowdSec plugin log level (default: INFO)

### Feature toggles
- `VPS_ENABLE_ECHO_TEST` - Enable echo test endpoint (true/false, default: true)
- `VPS_ENABLE_METRICS` - Expose node-exporter (9100) and Traefik metrics (8082) to the cluster over WireGuard; no credentials (true/false, default: true)

### Dead man's switch

Alertmanager sends a Watchdog heartbeat to the VPS every 2 minutes and 30 seconds.
If the heartbeat stops for longer than the grace period, the VPS sends a Pushover
notification independently of the cluster and Chaski.
- `VPS_DEADMAN_ENABLED` - Enable the watcher + its Traefik route (true/false, default: false)
- `VPS_DEADMAN_PING_TOKEN` - Secret path token for the ping URL `/ping/<token>` (generate with `openssl rand -hex 24`)
- `VPS_DEADMAN_GRACE_SECONDS` - Seconds without a ping before alerting (600 = 10 min; role default is 600 if unset)
- `VPS_DEADMAN_PUSHOVER_TOKEN` - Pushover application/API token (egress to api.pushover.net)
- `VPS_DEADMAN_PUSHOVER_USER` - Pushover user/group key

Ping endpoint is served locally by the VPS at `https://deadman.${VPS_PROXY_DOMAIN}/ping/<token>`.
Set the cluster's 1Password `alertmanager.ALERTMANAGER_HEARTBEAT_URL` field to this URL so the
Alertmanager `heartbeat` receiver pings it.

## Trivy: `trivy-server`
- `TRIVY_SERVER_TOKEN` - Authentication token for Trivy server (generate with `openssl rand -hex 32`)

The Trivy server URL is derived from your domain: `https://trivy.${SECRET_DOMAIN}`

## CrowdSec: `crowdsec`

- `CROWDSEC_VPS_TRAEFIK_BOUNCER_API_KEY` - key of the Traefik bouncer; the deploy registers it
- `CROWDSEC_VPS_FIREWALL_BOUNCER_API_KEY` - key of the firewall bouncer
- `CROWDSEC_ENROLL_KEY` - enrolls the engine in the CrowdSec console, if it isn't already

To replace a key, see [CrowdSec](vps.md#crowdsec).

## Geo-block: `maxmind`

- `MAXMIND_ACCOUNT_ID`, `MAXMIND_LICENSE_KEY` - download the country database
