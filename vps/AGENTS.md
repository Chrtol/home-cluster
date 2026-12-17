# VPS (Ansible)

CI/CD deploys the VPS Ansible configuration.

- Keep changes declarative and idempotent.
- Load secrets and configuration through the 1Password integration.
- Never hardcode secrets, domains, or public IP addresses. Private tunnel addresses are allowed unless they have a key in `cluster-secrets`. Treat any address with a key such as `DESKTOP_LAN_IP` as secret. The pre-commit leak scanner enforces this rule.
- Never print addresses or keys in public CI logs. Only values loaded from 1Password are masked.
