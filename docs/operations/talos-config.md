# Talos Configuration

`talos/genconfig.sh` renders `talos/clusterconfig/kubernetes-<node>.yaml` with plain
`talosctl gen config` plus the patches in `talos/patches/`. Talos and Kubernetes versions come from
the tuppr upgrade specs in `kubernetes/apps/system-upgrade/tuppr/upgrades/`.

Patches use the Talos 1.14 document format (`apiVersion: v1alpha1` + `kind:`),
not the old `machine:` / `cluster:` fields. A patch document merges into the
generated document of the same kind (and `name`, for named kinds); `$patch: delete`
removes a whole document or a map key.

- `global/`: every node, in the order listed in `genconfig.sh`
- `controller/`: control-plane nodes (all nodes here). Only files listed in
  `genconfig.sh` are used; `audit-policy*.yaml` are not.
- `node/<hostname>.yaml`: one per node. Hostname, NIC, address, VIP and kubelet
  `maxPods`; the file name is the node name the tasks take.

Field reference: `talosctl docs --config <dir>` writes every document kind.
