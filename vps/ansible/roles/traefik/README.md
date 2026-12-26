# Traefik Reverse Proxy Role

This Ansible role deploys Traefik as the VPS reverse proxy with full OpenTelemetry support including proper CLIENT/SERVER spans for working service graphs.

## Features

## Features

- ✅ OpenTelemetry tracing with proper CLIENT/SERVER spans
- ✅ HTTPS with your existing SSL certificates
- ✅ HTTP/2 and HTTP/3 support
- ✅ Authentik forward authentication (optional)
- ✅ Security headers middleware
- ✅ Rate limiting support
- ✅ Prometheus metrics
- ✅ Health check endpoint
- ✅ JSON structured logging

## Configuration

### Required Variables

```yaml
# Domain configuration
proxy_domain: "example.com"  # Your domain
proxy_envoy_gateway_ip: "<envoy-ip>"  # Envoy external gateway (reached over WireGuard)
proxy_ssl_cert_path: "/path/to/cert.pem"  # SSL certificate path
proxy_ssl_key_path: "/path/to/key.pem"    # SSL private key path
```

### Optional Variables

```yaml
# OpenTelemetry
traefik_otel_endpoint: "tempo-otlp.example.com:443"
traefik_service_name: "vps-traefik"
traefik_sample_rate: "0.75"

# Authentik (enable when ready)
traefik_enable_authentik: true
traefik_authentik_skip_verify: false

# Logging
traefik_log_level: "INFO"  # DEBUG, INFO, WARN, ERROR
```

## Authentik Integration

When you're ready to enable Authentik forward auth:

1. Set `traefik_enable_authentik: true` in your variables
2. Ensure Authentik is accessible at `https://authentik.{{ traefik_domain }}`
3. Configure a Proxy Provider in Authentik for Traefik
4. Re-run the playbook

## Monitoring

### Traces
- Traces are sent to Tempo via OTLP/gRPC, straight through the WireGuard tunnel.
  The hostname is not in public DNS; `extra_hosts` in the compose file resolves it
- Traefik refuses public requests for that hostname
- Service name: `vps-traefik`
- Both CLIENT and SERVER spans are properly created

### Metrics
- Prometheus metrics available internally
- Can be scraped by your monitoring stack

### Logs
- All logs output to stdout/stderr
- View with: `docker logs traefik`
- Access logs in JSON format

## Troubleshooting

### Service graph not showing connections?
- Check Tempo is receiving traces: `kubectl logs -n observability deployment/tempo-distributor`
- Wait ~30 seconds for service graph processor to update
- Verify service name is `vps-traefik` in traces

### Authentik forward auth not working?
- Verify Authentik is accessible from VPS
- Check the Proxy Provider configuration in Authentik
- Review Traefik logs for auth errors

## Directory Structure

```
/opt/traefik/
├── config/
│   ├── traefik.yml     # Static configuration
│   └── dynamic.yml     # Dynamic configuration (routes, services, TLS)
└── docker-compose.yml  # Container definition
```

## Links

- [Traefik Documentation](https://doc.traefik.io/traefik/)
- [Traefik OpenTelemetry](https://doc.traefik.io/traefik/observability/tracing/opentelemetry/)
- [Authentik Forward Auth](https://docs.goauthentik.io/providers/proxy/forward_auth/)
- [Gateway API](https://gateway-api.sigs.k8s.io/)