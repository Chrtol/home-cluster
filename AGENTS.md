# AGENTS.md

This file provides guidance to coding agents when working with code in this repository. Claude Code reads it through the import in `CLAUDE.md`, so shared rules go here.

## Project Overview

This is a Kubernetes home cluster deployment based on the onedr0p/cluster-template. It uses Talos Linux as the operating system and implements GitOps with Flux CD. The cluster includes a comprehensive set of applications for media management, monitoring, security, and networking.

## Architecture

**Core Infrastructure:**

- **Operating System**: Talos Linux in QEMU VMs on Proxmox hosts (not bare metal yet)
- **Kubernetes**: Deployed via Talos with 3 controller nodes (lenovo1, lenovo2, dell1)
- **GitOps**: Flux CD for cluster state management
- **Networking**: Cilium CNI with BGP load balancing
- **Storage**: Proxmox Ceph (RBD and CephFS via CSI drivers), TrueNAS with HDDs via NFS
- **DNS**: CoreDNS in-cluster; internal names via external-dns → AdGuard Home on OPNsense
- **Ingress**: Envoy Gateway
- **External Access**: VPS with Traefik → WireGuard tunnel → OPNSense → Envoy Gateway
- **Certificates**: cert-manager with Let's Encrypt

## Secrets Management

- Uses External Secrets with 1Password as the primary secrets backend
- SOPS with age encryption for certain in-cluster config files
- GitHub deploy key for Flux Git access
- Never create, edit, rotate, or delete anything in 1Password. Ask the user to make the change and only declare the required fields in Git.
- Keep 1Password field names globally unique because searches span all items. Prefix each field with the app name in uppercase snake case.
- In an ExternalSecret, map the prefixed field to the name the app expects. For T3 Code, use `remoteRef.property: T3_CODE_GH_TOKEN` and `secretKey: GH_TOKEN`.

## Networking

- **Cluster Network**: 10.0.30.0/24
- **API Server**: 10.0.30.50
- **Internal Gateway**: 10.0.30.43 (Envoy Gateway)
- **External Gateway**: 10.0.30.44 (Envoy Gateway, via VPS/Traefik)
- **BGP**: AS 64514 peering with 10.0.30.1 (AS 64513)
- **Domains**: Same domains used internally and externally (no split DNS)

## Important Notes

- All nodes are configured as both controllers and workers
- Uses external-dns to manage Cloudflare (external) and AdGuard Home on OPNSense (internal) DNS records

## Docs

`docs/` is the documentation for this repo, published as the cluster-docs site. The root `README.md` is the
site's home page.

Read the matching page before you start:

- Hardware, addresses, traffic, storage, alert paths: `docs/architecture.md`
- Adding or changing an app's database, storage, backup, login or S3 bucket: `docs/components.md`
- Backups, restores, rebuilding the cluster: `docs/operations/backup-restore.md`
- OPNsense, Ceph or NAS metrics, tracing: `docs/operations/monitoring.md`
- Talos node config: `docs/operations/talos-config.md`
- Anything under `nas/`: `docs/operations/nas.md`
- Anything under `vps/`: `docs/operations/vps.md` and `docs/operations/vps-secrets.md`

Keep it current:

- When a change makes a page wrong, or adds a manual step or a component, update the page in the same change.
- Write only what the manifests don't show: manual steps, reasons, pitfalls, recovery. No app lists, versions or copied config.
- Extend an existing page before adding one. A new page starts with a `# Title` line and gets a link in the root `README.md` and in the list above.
- Don't put READMEs next to manifests. The repo is public, so private details go in Outline.
- Mark steps you haven't tested as untested.

## Context and memory

- Use context-mode (`ctx_batch`, `ctx_execute`, `ctx_search`) for large outputs and print only the answer. This includes `kubectl get -o yaml/json`, `kubectl logs`, `flux build ks`, `kustomize build`, `helm template`, `talosctl logs/dmesg`, recursive searches under `kubernetes/`, and long files. Such output never goes straight into the conversation.
- Narrow Flux Operator MCP requests with `fields`, `grep`, and `since`. If a guard blocks a command, switch to context-mode. Never bypass the guard with a wrapper script. A `CTX_OK=1` prefix asks the owner; it is not a self-service bypass, so never use it without owner approval.
- If no Memini briefing arrived at session start, call `memory_briefing` once. Use `memory_recall` before repeating an earlier investigation.
- Store app and incident knowledge in Memini with the app name as a tag and `metadata.category` set. Always pass `tier`, because a save without it expires in 72 hours: `semantic` for decisions and root causes, `procedural` for how-tos.
- Keep standing rules and working agreements in project instruction files, unless your harness has its own file memory for them.

## Repository Instructions

- Always remember I am using FluxCD and kustomizations
- Flux follows the `deploy` branch, which CI moves to `main` after validation passes. Never commit to `deploy`; see `docs/architecture.md`
- I have a webhook to reconcile on Git push, so never manually reconcile unless fixing a specific issue with a HelmRelease or Kustomization
- Storage: Proxmox Ceph for fast storage, TrueNAS via NFS for bulk/media storage
- PostgreSQL is the preferred database; use it for new apps when possible
- Never use `kubectl apply` since I am using FluxCD
- Never suggest using the task commands
- By default, never run `git add` or `git commit`; give me a one-line commit message based on the changed files in the format `verb(app): summary`, for example `fix(reptile-tracker): revert timezone changes in scheduler to fix notification crashes`
- Commit or push only when I explicitly tell you to, including during an outage. Stage only the files you changed, and never include someone else's uncommitted work
- Before using `kubectl` or `talosctl`, always prefix the command with `export KUBECONFIG=/home/chrto/Homelab/github/chrtol/home-cluster/kubeconfig &&`
- In the T3 Code VM (user `t3`), `KUBECONFIG` is already set to `/run/t3-kube/config`. Run `kubectl` and `flux` without the export prefix. There is no Talos access there
- For reusable patterns (auth/OIDC, backup, gatus, PVC provisioning, etc.), create generalized components in `/kubernetes/components/`
- Prefer OCI repositories over Helm repositories for HelmReleases
- Place working documents (plans, audits, checklists) in `/ai-activity/`, which is not in Git; lasting documentation goes in `docs/`. Create a topic subfolder when multiple documents are needed
- Never mention a domain in a file; always use variable substitution

## Outages

- Check the cluster state first: nodes, Flux Kustomizations and HelmReleases, then the app's events and logs. Do this before changing anything.
- Make the smallest fix that restores service. Put permanent fixes in Git and let Flux deploy them.
- Suspend a Flux resource only when it would undo the fix. Say that you did, and resume it once the fix is in Git.
