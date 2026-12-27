# VPS (Ansible)

Ansible configuration for the VPS, deployed via CI/CD.

- Keep changes declarative and idempotent.
- Load all secrets and configuration through the 1Password integration.
- Never hardcode secrets, domains, or public IP addresses. Private tunnel addresses are fine, but any address that has a key in `cluster-secrets` (such as `DESKTOP_LAN_IP`) is a secret here too. The pre-commit leak scanner enforces this rule.
- CI logs are public and only values loaded from 1Password are masked, so never print addresses or keys.
