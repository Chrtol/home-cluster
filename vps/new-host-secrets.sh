#!/usr/bin/env bash
# Creates the two secrets a server keeps across reinstalls and stores them in
# its 1Password item: a fixed SSH host key and the hash of the admin user's
# password, which it reads from the item's PREFIX_PASSWORD field.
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
command -v jq >/dev/null || { echo "jq is not installed." >&2; exit 1; }
item_json="$(op item get "$item" --vault "$vault" --format json)" || { echo "Item $item not found in $vault." >&2; exit 1; }

pw="$(op read "op://$vault/$item/${prefix}_PASSWORD" 2>/dev/null || true)"
[ -n "$pw" ] || { echo "Field ${prefix}_PASSWORD in $vault/$item is missing or empty; it holds the admin user's password." >&2; exit 1; }
hash="$(printf '%s' "$pw" | openssl passwd -6 -stdin)"
unset pw

# The CLI refuses to save a Password-type item whose built-in password field is
# empty ("Password item requires ps value"), so that field gets a pointer.
filler=()
if [ "$(jq -r 'if .category == "PASSWORD" and ([.fields[]? | select(.id == "password") | .value // ""] | join("")) == "" then "empty" else "ok" end' <<<"$item_json")" = empty ]; then
  filler=("password=see the ${prefix}_ fields")
fi

# Memory-backed where available, so the private key never reaches a disk
work="$(mktemp -d -p "$([ -d /dev/shm ] && echo /dev/shm || echo "${TMPDIR:-/tmp}")")"
trap 'rm -rf "$work"' EXIT

ssh-keygen -q -t ed25519 -N '' -C "$item" -f "$work/host_key"

op item edit "$item" --vault "$vault" "${filler[@]}" \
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
