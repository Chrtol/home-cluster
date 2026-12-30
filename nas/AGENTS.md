# NAS (Ansible)

Ansible configuration for TrueNAS, deployed via CI/CD. Git is the only source of truth.

- Change settings through the TrueNAS middleware, never by editing system files: an upgrade wipes those.
- In modules, use `truenas_api_client`, not `midclt`: under sudo, TrueNAS kills commands with an argument over 4 KB.
- Never manage pools, disks or datasets here.
- Load secrets from 1Password. CI logs are public, so never print keys, tokens or
  live settings: name the changed fields, not their values.
- A role that removes what isn't in Git checks everything first and removes last. It must never delete data.
