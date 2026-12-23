#!/bin/sh
# Runs as root on every boot. Flux substitutes braced variables in this
# directory, so scripts use the $name form only.
set -eu
config=/etc/t3config

# Debian keeps /tmp in memory, and agents put media files there.
if [ "$(stat -f -c %T /tmp)" = tmpfs ]; then
  install -d -m 1777 /var/lib/t3-tmp
  mount --bind /var/lib/t3-tmp /tmp
fi

install -d -m 0755 /etc/mise /etc/codex
install -m 0644 "$config/gitconfig" /etc/gitconfig
install -m 0644 "$config/mise.toml" /etc/mise/config.toml
install -m 0644 "$config/codex.toml" /etc/codex/config.toml
# Debian resets PATH in /etc/profile for login shells.
printf 'set -a\n. %s/env\nset +a\n' "$config" > /etc/profile.d/t3.sh

install -d -m 0700 -o t3 -g t3 /home/t3 /home/t3/projects /home/t3/.codex
/bin/sh "$config/kubeconfig.sh" || echo "No cluster access: could not write the kubeconfig" >&2
/bin/sh "$config/install.sh"

# The ai-vids project still uses the path from before the folder moved into ai.
install -d -m 0755 /mnt/z
rmdir /mnt/z/ai-vids 2>/dev/null || true
ln -sfn ai/ai-vids /mnt/z/ai-vids

units=/run/systemd/system
install -m 0644 "$config/t3-code.service" "$units/"
# systemd requires mount units to be named after their escaped path.
for type in mount automount; do
  install -m 0644 "$config/ai.$type" "$units/$(systemd-escape --path --suffix="$type" /mnt/z/ai)"
done
systemctl daemon-reload
systemctl --no-block start "$(systemd-escape --path --suffix=automount /mnt/z/ai)" t3-code.service
