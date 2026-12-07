#!/usr/bin/env bash
# Render every node's Talos machine config into clusterconfig/ with upstream
# talosctl (talhelper, which did this before, is archived).
#
# Versions come from the tuppr upgrade specs, so the config always matches what
# tuppr rolls out and Renovate bumps one place only. Secrets and the cluster
# domain stay in SOPS and are only decrypted into a temp dir.
set -euo pipefail

# Optional output dir, e.g. a scratch dir to diff before replacing clusterconfig/.
out_dir=$(realpath -m "${1:-$(dirname "$0")/clusterconfig}")
cd "$(dirname "$0")"

tuppr=../kubernetes/apps/system-upgrade/tuppr/upgrades
talos_version=$(yq '.spec.talos.version' "$tuppr/talosupgrade.yaml")
kubernetes_version=$(yq '.spec.kubernetes.version' "$tuppr/kubernetesupgrade.yaml")

# Image Factory schematic of the nodes' system extensions.
installer=factory.talos.dev/installer/95d432d6bb450a67e801a6ae77c96a67e38820b62ba4159ae7e997e1695207f7

nodes=(lenovo1 lenovo2 dell1)
endpoints=(10.0.30.100 10.0.30.101 10.0.30.102)

global_patches=(
  patches/global/legacy-behaviour.yaml
  patches/global/machine-files.yaml
  patches/global/machine-kubelet.yaml
  patches/global/machine-network.yaml
  patches/global/machine-sysctls.yaml
  patches/global/machine-time.yaml
)
controller_patches=(
  patches/controller/admission-controller-patch.yaml
  patches/controller/cluster.yaml
  patches/controller/talos-api-access.yaml
)

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sops -d talsecret.sops.yaml > "$tmp/secrets.yaml"
cluster_domain=$(sops -d --extract '["clusterDomain"]' talenv.sops.yaml)
sans=(127.0.0.1 10.0.30.50 "home-cluster.${cluster_domain}")

args=()
for p in "${global_patches[@]}"; do args+=(--config-patch "@$p"); done
for p in "${controller_patches[@]}"; do args+=(--config-patch-control-plane "@$p"); done

talosctl gen config kubernetes https://10.0.30.50:6443 \
  --with-secrets "$tmp/secrets.yaml" \
  --talos-version "${talos_version%.*}" \
  --kubernetes-version "${kubernetes_version#v}" \
  --install-disk /dev/sda \
  --install-image "${installer}:${talos_version}" \
  --additional-sans "$(IFS=,; echo "${sans[*]}")" \
  --with-docs=false --with-examples=false \
  --output-types controlplane,talosconfig \
  --output "$tmp/out" \
  "${args[@]}"

mkdir -p "$out_dir"
for node in "${nodes[@]}"; do
  out="${out_dir}/kubernetes-${node}.yaml"
  talosctl machineconfig patch "$tmp/out/controlplane.yaml" \
    --patch "@patches/node/${node}.yaml" --output "$out"
  chmod 600 "$out"
  talosctl validate --mode metal --strict --config "$out" >/dev/null
  echo "rendered $out (Talos ${talos_version}, Kubernetes ${kubernetes_version})"
done

talosctl --talosconfig "$tmp/out/talosconfig" config endpoint "${endpoints[@]}"
talosctl --talosconfig "$tmp/out/talosconfig" config node "${endpoints[0]}"
install -m 600 "$tmp/out/talosconfig" "${out_dir}/talosconfig"
