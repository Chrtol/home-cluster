# NAS (Ansible)

Ansible configuration for TrueNAS, deployed via CI/CD. Git is the only source of truth.

- Change settings through the TrueNAS middleware (`midclt`), never by editing system files: an upgrade wipes those.
- Never manage pools, disks or datasets here.
- Load secrets from 1Password. CI logs are public, so never print keys or tokens.
- A role that removes what isn't in Git must refuse an empty list, and must never delete data.
