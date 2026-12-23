#!/bin/sh
set -eu
umask 077

# Install missing system pins without reading personal or project tool requests.
(
  cd /
  unset GH_TOKEN
  export MISE_CONFIG_DIR=/tmp/mise-bootstrap
  mise install --jobs 2
  # Real binaries, ahead of the shims on PATH. Inside the home-cluster repo a shim
  # refuses to run, or points KUBECONFIG at a file that is not there.
  mkdir -p "$HOME/.local/share/t3-tools"
  for tool in kubectl flux; do
    ln -sfn "$(mise which "$tool")" "$HOME/.local/share/t3-tools/$tool"
  done
)

cd "$HOME/projects"
# The server prints a pairing credential to stdout.
exec t3 serve --host 0.0.0.0 --port 3773 >/dev/null 2>&1
