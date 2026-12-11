#!/usr/bin/env bash
# Scan the repository for plaintext occurrences of the values held in
# cluster-secrets.sops.yaml, and of the names in .githooks/leak-needles.sops.yaml.
# This repo is public: secrets only ever appear as ${VAR} substitutions, and the
# needles (private service names, domains, usernames) never appear at all.
#
#   staged            files staged for commit, read from the index (pre-commit)
#   push <rev-args>   commits in the range about to be pushed (pre-push)
#   tree              every tracked file
#   history           every commit reachable from any ref
#
# The needles come from the same SOPS file Flux substitutes from, so there is no
# second copy of the domain to keep in sync -- and nothing secret is committed.
# Findings name the file and the key, never the value: terminal scrollback and
# CI logs on a public repo are not a safe place for it.
set -euo pipefail
set +x

readonly SECRETS_FILE="kubernetes/components/common/cluster-secrets.sops.yaml"
readonly ALLOW_FILE=".githooks/leak-allow.txt"
# Strings that must never appear at all, not even behind a substitution: names,
# domains and usernames of private services. Same layout as the secrets file
# (stringData: KEY: value), edited with `sops edit`. Optional, matched without
# regard to case.
readonly NEEDLES_FILE=".githooks/leak-needles.sops.yaml"
# Public by nature -- github.com and friends are in image refs everywhere.
readonly SKIP_KEYS="SECRET_TIMEZONE FORGE_GIT_HOST FORGE_API_HOST"
readonly MIN_LEN=5

mode="${1:-tree}"
declare -a range=("${@:2}")
cd "$(git rev-parse --show-toplevel)"

# git run from an editor's UI inherits none of mise's environment, so sops, yq
# and the age key all have to be found the hard way or every GUI commit dies on
# "sops not on PATH".
shims="${MISE_DATA_DIR:-$HOME/.local/share/mise}/shims"
[[ -d "$shims" ]] && PATH="$shims:$PATH"
export SOPS_AGE_KEY_FILE="${SOPS_AGE_KEY_FILE:-$PWD/age.key}"

for tool in sops yq; do
  command -v "$tool" >/dev/null \
    || { echo "scan-secret-leaks: $tool not found (mise install, or add its shims to PATH)" >&2; exit 2; }
done
[[ -r "$SOPS_AGE_KEY_FILE" ]] \
  || { echo "scan-secret-leaks: cannot read age key at $SOPS_AGE_KEY_FILE" >&2; exit 2; }

# Held in shell memory only: no temp file and no process argument, so the
# plaintext never reaches disk or another user's ps output.
#
# Checked explicitly rather than leant on set -e: a failure inside the process
# substitution below does not reach the parent shell, so a broken sops would
# leave pairs empty and the scan would cheerfully report "clean" -- failing open
# is the one outcome a guard like this must never have.
if ! plain=$(sops decrypt "$SECRETS_FILE" 2>&1); then
  printf 'scan-secret-leaks: cannot decrypt %s\n%s\n' "$SECRETS_FILE" "$plain" >&2
  exit 2
fi
mapfile -t pairs < <(yq -r '.stringData | to_entries[] | [.key, .value] | @tsv' <<<"$plain")
unset plain
if (( ${#pairs[@]} < 2 )); then
  echo "scan-secret-leaks: read ${#pairs[@]} keys from $SECRETS_FILE, expected several" >&2
  exit 2
fi

# A needles file that exists but does not decrypt is an error, for the same
# fail-closed reason as above.
declare -a needles=()
if [[ -f "$NEEDLES_FILE" ]]; then
  if ! plain=$(sops decrypt "$NEEDLES_FILE" 2>&1); then
    printf 'scan-secret-leaks: cannot decrypt %s\n%s\n' "$NEEDLES_FILE" "$plain" >&2
    exit 2
  fi
  mapfile -t needles < <(yq -r '(.stringData // {}) | to_entries[] | [.key, .value] | @tsv' <<<"$plain")
  unset plain
fi

declare -a allow=()
[[ -f "$ALLOW_FILE" ]] && mapfile -t allow < <(grep -vE '^[[:space:]]*(#|$)' "$ALLOW_FILE" || true)

is_allowed() { # <file> <key>
  local entry
  for entry in ${allow[@]+"${allow[@]}"}; do
    [[ "$1:$2" == $entry ]] && return 0
  done
  return 1
}

# One walk of the range, annotating every added line with its commit and file,
# rather than re-running git once per secret.
added=""
if [[ "$mode" == push ]]; then
  added=$(
    git log -p --no-color --format='commit %h' ${range[@]+"${range[@]}"} \
      | awk '/^commit /      { c = $2 }
             /^\+\+\+ b\//    { f = substr($0, 7) }
             /^\+/ && !/^\+\+\+/ { print c "\t" f "\t" substr($0, 2) }'
  )
  [[ -z "$added" ]] && { echo "scan-secret-leaks: no added lines in range"; exit 0; }
fi

declare -a staged=()
if [[ "$mode" == staged ]]; then
  mapfile -t staged < <(git diff --cached --name-only --diff-filter=ACMR)
  [[ ${#staged[@]} -eq 0 ]] && { echo "scan-secret-leaks: nothing staged"; exit 0; }
fi

# --cached reads the index, so it sees exactly what the commit will contain --
# not the working tree, which may hold unstaged fixes that mask a leak.
#
# push looks at added lines only, per commit in the outgoing range. The pickaxe
# was wrong here: it flags any commit where the occurrence count *changed*, so
# the commit that REMOVES a leak got blocked alongside the one that added it --
# the guard refusing to let its own remediation through. Scanning added lines
# per commit still catches a value introduced and then removed inside the range
# (the blob ships either way), while a pure removal is correctly silent.
search() { # <value> [-i]
  local icase=("${@:2}")
  case "$mode" in
    staged)  git grep --cached -I -n --no-color ${icase[@]+"${icase[@]}"} -F -e "$1" -- ${staged[@]+"${staged[@]}"} || true ;;
    tree)    git grep -I -n --no-color ${icase[@]+"${icase[@]}"} -F -e "$1" -- . || true ;;
    push)    grep ${icase[@]+"${icase[@]}"} -F -- "$1" <<<"$added" || true ;;
    history) git log --all --oneline ${icase[@]+"${icase[@]}"} -S"$1" || true ;;
    *) echo "scan-secret-leaks: unknown mode '$mode' (staged|push|tree|history)" >&2; exit 2 ;;
  esac
}

findings=0
scan() { # <search flag or ""> <key\tvalue>...
  local flag="$1" pair key value hit location file
  shift
  for pair in "$@"; do
    key="${pair%%$'\t'*}"
    value="${pair#*$'\t'}"
    [[ " $SKIP_KEYS " == *" $key "* ]] && continue
    (( ${#value} < MIN_LEN )) && continue

    while IFS= read -r hit; do
      [[ -z "$hit" ]] && continue
      if [[ "$mode" == push ]]; then
        location="commit ${hit%%$'\t'*} $(cut -f2 <<<"$hit")"
        file="$(cut -f2 <<<"$hit")"
      elif [[ "$mode" == history ]]; then
        location="commit ${hit%% *}"
        file=""
      else
        file="${hit%%:*}"
        location="$file:$(cut -d: -f2 <<<"$hit")"
      fi
      [[ -n "$file" ]] && is_allowed "$file" "$key" && continue
      printf '  %-70s %s\n' "$location" "$key"
      findings=$((findings + 1))
    done < <(search "$value" ${flag:+"$flag"})
  done
}

scan "" ${pairs[@]+"${pairs[@]}"}
scan -i ${needles[@]+"${needles[@]}"}

if (( findings > 0 )); then
  cat >&2 <<EOF

$findings plaintext secret value(s) found in mode '$mode'.
A cluster secret: replace it with its \${KEY} substitution. A key from
$NEEDLES_FILE: remove the string, it must not appear at all.
Add a '<path>:<KEY>' line to $ALLOW_FILE only for a false positive.
EOF
  exit 1
fi

echo "scan-secret-leaks: clean ($mode)"
