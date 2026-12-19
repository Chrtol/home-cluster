#!/bin/sh
# Keep versions and checksums in sync with image/Dockerfile until the pod is retired.
set -eu
# Keep the large archives off the guest's small /run tmpfs.
archive=$(mktemp /var/tmp/t3-install.XXXXXXXX)
trap 'rm -f -- "$archive"' EXIT

# install_release NAME STRIP SHA256 URL
install_release() {
  dest=/opt/$1
  if [ "$(cat "$dest/.sha256" 2>/dev/null)" = "$3" ]; then
    return 0
  fi
  curl --fail --silent --show-error --location --proto '=https' --retry 5 --retry-all-errors "$4" -o "$archive"
  printf '%s  %s\n' "$3" "$archive" | sha256sum -c -
  rm -rf -- "$dest.new"
  mkdir -p "$dest.new"
  tar --no-same-owner -xzf "$archive" --strip-components="$2" -C "$dest.new"
  printf '%s\n' "$3" > "$dest.new/.sha256"
  rm -rf -- "$dest"
  mv "$dest.new" "$dest"
}

github=https://github.com
install_release t3 1 f1ba7ef3a640126cfdffd328e2ddbc3d634aa251189889f10b2242a481d413ca \
  "$github/pingdotgg/t3code/releases/download/v0.1.16/t3-0.1.16-linux-x64.tar.gz"
install_release codex 0 493626d618ba486c9322d273f475d28ab55d45301c4827f148b702a39377a84d \
  "$github/openai/codex/releases/download/rust-v0.178.0/codex-package-x86_64-unknown-linux-musl.tar.gz"
install_release mise 1 05e5e54d05d5babc491f7eae3173a55d73a17101c0391d0d9102b09578db1119 \
  "$github/jdx/mise/releases/download/v2026.12.10/mise-v2026.12.10-linux-x64.tar.gz"
install_release gh 1 09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e \
  "$github/cli/cli/releases/download/v2.108.0/gh_2.108.0_linux_amd64.tar.gz"

# Existing mise shims point at /usr/local/bin/mise.
ln -sfn /opt/mise/bin/mise /usr/local/bin/mise
ln -sfn /opt/gh/bin/gh /usr/local/bin/gh
