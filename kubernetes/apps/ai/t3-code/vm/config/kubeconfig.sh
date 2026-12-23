#!/bin/sh
# Writes the cluster login for t3 to /run, which is in memory and never backed up.
set -eu
umask 077
disk=/run/t3-kube-disk
kube=/run/t3-kube
rm -rf -- "$kube"
udevadm settle --timeout=30 || true
mkdir -p "$disk"
mount -t iso9660 -o ro,overriderockperm,uid=0,gid=0,mode=0400,dmode=0500 /dev/disk/by-label/t3kube "$disk"
trap 'umount "$disk"' EXIT
test -s "$disk/token"
ca=$(base64 -w0 "$disk/ca.crt")
token=$(cat "$disk/token")
install -d -m 0700 -o t3 -g t3 "$kube"
# The Service address works without DNS and is in the API certificate.
cat > "$kube/config" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: home-cluster
    cluster:
      server: https://10.43.0.1:443
      certificate-authority-data: $ca
users:
  - name: t3-code-vm
    user:
      token: $token
contexts:
  - name: home-cluster
    context:
      cluster: home-cluster
      user: t3-code-vm
current-context: home-cluster
EOF
chown t3:t3 "$kube/config"
chmod 0400 "$kube/config"
