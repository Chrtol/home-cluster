# Home Cluster Documentation

Welcome to the comprehensive documentation for the Kubernetes home cluster. This documentation covers everything from high-level architecture to specific operational procedures.

## Quick Start

- **New to the cluster?** Start with the [Overview](architecture/overview.md)
- **Need to restore something?** See [Backup & Restore](operations/backup-restore.md)

## Documentation Structure

### 🏗️ Architecture
- [**Overview**](architecture/overview.md) - High-level cluster architecture and design decisions
- [**Networking**](architecture/networking.md) - Network topology, IP ranges, and routing
- [**Storage**](architecture/storage.md) - Storage systems (Ceph, NFS, TrueNAS)

### 📱 Applications
- [**Application Catalog**](applications/README.md) - Complete inventory of running applications
- [**Media Services**](applications/media/) - Plex, Sonarr, Radarr, and media management
- [**Monitoring**](applications/monitoring/) - Prometheus, Grafana, and observability
- [**Security**](applications/security/) - Authentik, LLDAP, and authentication
- [**Infrastructure**](applications/infrastructure/) - Core services and databases
- [**Default Namespace**](applications/default/) - Productivity and utility applications

### ⚙️ Operations
- [**Backup & Restore**](operations/backup-restore.md) - Backup strategies and recovery procedures

### 🖥️ Hardware
- [**Inventory**](hardware/inventory.md) - Physical hardware specifications

## Cluster Overview

This is a production-ready Kubernetes home cluster running on **Talos Linux** with **Flux CD** for GitOps. The cluster includes:

- **3 Control Plane Nodes**: Lenovo ThinkCentre M75q (lenovo1, lenovo2) + Dell OptiPlex 3080 (dell1)
- **Network**: 10.0.30.0/24 with BGP load balancing via Cilium
- **Storage**: Ceph RBD + CephFS for persistent storage, TrueNAS for media and backups
- **Applications**: 40+ applications covering media, monitoring, security, and productivity

## Key Features

- **GitOps**: All configuration managed via Git with Flux CD
- **High Availability**: Multi-node control plane with automatic failover
- **Alerting** uses Alertmanager and Chaski to deliver Discord and Pushover notifications.
- **Automated Backups**: Kopiur for app volumes and CloudNativePG for databases, copied off-site daily
- **External Access**: VPS with Traefik, over a WireGuard tunnel
- **Monitoring**: Complete observability stack with Prometheus, Grafana, and Gatus
- **Security**: SSO via Authentik, LLDAP directory, and comprehensive RBAC

## Getting Help

- **Documentation Issues**: Create an issue in this repository
- **Application Issues**: See specific application documentation in [Applications](applications/)

## Recent Changes

- Moved notification delivery to Chaski and configured a separate VPS watchdog for monitoring outages.
- **Storage Migration**: Migrated to TrueNAS RAIDZ1 with 36TB capacity and NVMe L2ARC cache
- **Backup Implementation**: Deployed Kopiur for application backups and CloudNative-PG for database backups
- **Monitoring Enhancement**: Complete observability with multi-source alert routing and daily analytics

---

**Last Updated**: 2025-07-19  
**Cluster Version**: Kubernetes 1.31.4 on Talos Linux 1.9.0