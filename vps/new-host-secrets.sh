#!/usr/bin/env bash
# Creates the two secrets a server keeps across reinstalls and stores them in
# its 1Password item: a fixed SSH host key and the admin user's password hash.
# Nothing secret is printed; only the public host key is shown.
#
#   vps/new-host-secrets.sh            # vps2: item vps-2-wireguard, prefix VPS_2
#   vps/new-host-secrets.sh ITEM PREFIX
#
# Running it again replaces the host key: do that only right before a reinstall,
# because the running server keeps the old one until it is bootstrapped again.

set -euo pipefail
set +x

item="${1:-vps-2-wireguard}"
prefix="${2:-VPS_2}"
vault=Lab

command -v op >/dev/null || { echo "The 1Password CLI (op) is not installed." >&2; exit 1; }
op vault get "$vault" >/dev/null || { echo 'Sign in first, in this shell: eval "$(op signin)"' >&2; exit 1; }
op item get "$item" --vault "$vault" >/dev/null || { echo "Item $item not found in $vault." >&2; exit 1; }

# Memory-backed where available, so the private key never reaches a disk
work="$(mktemp -d -p "$([ -d /dev/shm ] && echo /dev/shm || echo "${TMPDIR:-/tmp}")")"
trap 'rm -rf "$work"' EXIT

ssh-keygen -q -t ed25519 -N '' -C "$item" -f "$work/host_key"

while :; do
  read -rsp "Password for the admin user on the server: " pw1; echo
  read -rsp "Again: " pw2; echo
  [ -n "$pw1" ] && [ "$pw1" = "$pw2" ] && break
  echo "Empty or not the same; try again." >&2
done
hash="$(printf '%s' "$pw1" | openssl passwd -6 -stdin)"
unset pw1 pw2

op item edit "$item" --vault "$vault" \
  "${prefix}_SSH_HOST_PRIVATE_KEY[password]=$(cat "$work/host_key")" \
  "${prefix}_SSH_HOST_KEY[text]=$(cut -d' ' -f1,2 "$work/host_key.pub")" \
  "${prefix}_ADMIN_PASSWORD_HASH[password]=$hash" >/dev/null

# A field that flattened the key's line breaks would only show up as a failed
# workflow run, so read it back the way CI does.
op read "op://$vault/$item/${prefix}_SSH_HOST_PRIVATE_KEY" > "$work/readback"
chmod 600 "$work/readback"
if [ "$(ssh-keygen -y -f "$work/readback" 2>/dev/null | cut -d' ' -f1,2)" != "$(cut -d' ' -f1,2 "$work/host_key.pub")" ]; then
  echo "1Password did not return the private key intact; the field is not usable. Nothing on the server was changed." >&2
  exit 1
fi

echo "Stored in $vault/$item: ${prefix}_SSH_HOST_PRIVATE_KEY, ${prefix}_SSH_HOST_KEY, ${prefix}_ADMIN_PASSWORD_HASH"
echo "Public host key: $(cut -d' ' -f1,2 "$work/host_key.pub")"
