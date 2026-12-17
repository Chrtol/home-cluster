#!/bin/sh
set -eu
umask 077

# Install missing system pins without reading personal or project tool requests.
(
    cd /
    unset GH_TOKEN
    MISE_CONFIG_DIR=/tmp/mise-bootstrap mise install --jobs 2
)

mkdir -p "$HOME/projects"
cd "$HOME/projects"
# The server prints a pairing credential to stdout.
exec t3 serve --host 0.0.0.0 --port 3773 >/dev/null
