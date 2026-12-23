# AGENTS.md

This file provides guidance to Codex when working with code in this repository.

## Project Overview

This is a Kubernetes home cluster deployment based on the onedr0p/cluster-template. It uses Talos Linux as the operating system and implements GitOps with Flux CD. The cluster includes a comprehensive set of applications for media management, monitoring, security, and networking.

## Architecture

**Core Infrastructure:**

- **Operating System**: Talos Linux in QEMU VMs on Proxmox hosts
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

## Context and memory

- Use context-mode (`ctx_batch`, `ctx_execute`, `ctx_search`) for large outputs and return only the relevant findings. This includes Kubernetes YAML, JSON and logs, Flux and Kustomize builds, Helm templates, Talos logs and dmesg, recursive searches under `kubernetes/`, and long files.
- Narrow Flux Operator MCP requests with `fields`, `grep`, and `since`. If a guard blocks a command, switch to context-mode. Never bypass the guard with a wrapper or use `CTX_OK=1` without owner approval.
- If no Memini briefing arrived at session start, call `memory_briefing` once. Use `memory_recall` before repeating an earlier investigation.
- Keep standing rules and working agreements in project instruction files. Store app and incident knowledge in Memini with the app name as a tag and `metadata.category` set. Use the `semantic` tier for decisions and root causes and `procedural` for how-tos.

## Repository Instructions

- Always remember I am using FluxCD and kustomizations
- I have a webhook to reconcile on Git push, so never manually reconcile unless fixing a specific issue with a HelmRelease or Kustomization
- Storage: Proxmox Ceph for fast storage, TrueNAS via NFS for bulk/media storage
- PostgreSQL is the preferred database; use it for new apps when possible
- Never use `kubectl apply` since I am using FluxCD
- Never suggest using the task commands
- By default, never run `git add` or `git commit`; give me a one-line commit message based on the changed files in the format `verb(app): summary`, for example `fix(reptile-tracker): revert timezone changes in scheduler to fix notification crashes`
- Commit or push only when I explicitly tell you to, including during an outage. Stage only the files you changed, and never include someone else's uncommitted work
- Before using `kubectl` or `talosctl`, prefix the command with `export KUBECONFIG=/home/chrto/Homelab/github/chrtol/home-cluster/kubeconfig &&`
- In the T3 Code VM (user `t3`), `KUBECONFIG` is already set to `/run/t3-kube/config`. Run `kubectl` and `flux` without the export prefix. There is no Talos access there
- For reusable patterns (auth/OIDC, backup, gatus, PVC provisioning, etc.), create generalized components in `/kubernetes/components/`
- Prefer OCI repositories over Helm repositories for HelmReleases
- Place Markdown documents in `/ai-activity/`; create a topic subfolder when multiple documents are needed
- Never mention a domain in a file; always use variable substitution

## Outages

- Check the cluster state first: nodes, Flux Kustomizations and HelmReleases, then the app's events and logs. Do this before changing anything.
- Make the smallest fix that restores service. Put permanent fixes in Git and let Flux deploy them.
- Suspend a Flux resource only when it would undo the fix. Say that you did, and resume it once the fix is in Git.
