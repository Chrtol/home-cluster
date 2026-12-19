#!/bin/sh
set -eu
test "$(id -u):$(id -g)" = 1000:1000
codex --version
bwrap --version
probe=$(mktemp -d "$HOME/projects/probe.XXXXXXXX")
trap 'rm -rf -- "$probe"' EXIT
mkdir "$probe/work"
printf 'unchanged\n' > "$probe/outside"
# Prove both writes are possible for this user before applying the policy.
test -w "$probe/outside"
codex sandbox -P :workspace -C "$probe/work" -- /usr/bin/python3 -c '
import errno
from pathlib import Path
outside = Path("../outside")
assert outside.read_text() == "unchanged\n"
try:
    outside.write_text("modified")
except OSError as error:
    if error.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
        raise
else:
    raise SystemExit("Sandbox allowed an outside write")
Path("result").write_text(str(6 * 7))'
test "$(cat "$probe/work/result")" = 42
test "$(cat "$probe/outside")" = unchanged
echo "T3 passed the Codex workspace and outside-write checks"
