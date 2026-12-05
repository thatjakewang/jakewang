#!/usr/bin/env bash
# Move every pin in requirements.txt and requirements-dev.txt to the newest
# versions that resolve together, then recompile requirements.lock for the
# Droplet. Run by .github/workflows/deps.yml; safe to run locally too.
set -euo pipefail
cd "$(dirname "$0")/../.."

TARGET=(--python-version 3.12 --python-platform x86_64-unknown-linux-gnu)
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

bump() {
  local file="$1"
  # The same packages without their pins, resolved together to the newest set.
  grep -E '^[A-Za-z]' "$file" | sed 's/[=<>~!].*//' > "$tmp/unpinned.in"
  uv pip compile "$tmp/unpinned.in" "${TARGET[@]}" --upgrade --no-header --no-annotate \
    --quiet -o "$tmp/resolved.txt"
  # Rewrite only the version on each pinned line; comments and order stay.
  python3 - "$file" "$tmp/resolved.txt" <<'PY'
import re, sys
path, resolved = sys.argv[1], sys.argv[2]
norm = lambda name: re.sub(r"[-_.]+", "-", name).lower()
latest = {}
for line in open(resolved):
    if "==" in line:
        name, version = line.strip().split("==", 1)
        latest[norm(name)] = version
out = []
for line in open(path):
    # name, optional [extras], ==version, rest of line
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?==(\S+)(.*)$", line.rstrip("\n"))
    if m and norm(m.group(1)) in latest:
        name, extras, rest = m.group(1), m.group(2) or "", m.group(4)
        line = f"{name}{extras}=={latest[norm(name)]}{rest}\n"
    out.append(line)
open(path, "w").writelines(out)
PY
}

bump requirements.txt
bump requirements-dev.txt
# Same command the lock's header records, so the header stays unchanged.
uv pip compile requirements.txt -o requirements.lock "${TARGET[@]}" --quiet
