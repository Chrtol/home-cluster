#!/bin/sh
# Runs as root on every boot. Flux substitutes braced variables in this
# directory, so scripts use the $name form only.
set -eu
config=/etc/t3config

install -d -m 0755 /etc/mise /etc/codex
install -m 0644 "$config/gitconfig" /etc/gitconfig
install -m 0644 "$config/mise.toml" /etc/mise/config.toml
install -m 0644 "$config/codex.toml" /etc/codex/config.toml
# Debian resets PATH in /etc/profile for login shells.
printf 'set -a\n. %s/env\nset +a\n' "$config" > /etc/profile.d/t3.sh

install -d -m 0700 -o t3 -g t3 /home/t3 /home/t3/projects /home/t3/.codex
/bin/sh "$config/install.sh"

install -m 0644 "$config/ai-vids.service" "$config/t3-code.service" /run/systemd/system/
systemctl daemon-reload
systemctl --no-block start ai-vids.service t3-code.service
