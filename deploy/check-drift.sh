#!/usr/bin/env bash
# Compare the server config files in deploy/ with what is live on the Droplet.
# Read-only: one SSH connection that tars the live files back. Exits 1 if
# anything differs or is missing.
#
#   deploy/check-drift.sh [user@host]      (default: root@152.42.180.40)
#
# One connection on purpose: the Droplet rate-limits new SSH connections, and a
# connection per file was enough to get locked out for a while.
set -uo pipefail

host="${1:-root@152.42.180.40}"
here="$(cd "$(dirname "$0")" && pwd)"

# repo file (under deploy/)                 live path on the Droplet
files=(
  "nginx/jakewang                            /etc/nginx/sites-available/jakewang"
  "systemd/jakewang.service                  /etc/systemd/system/jakewang.service"
  "systemd/jakewang.service.d/run-as.conf    /etc/systemd/system/jakewang.service.d/run-as.conf"
  "sudoers/jakewang-deploy                   /etc/sudoers.d/jakewang-deploy"
  "backup/jakewang-backup                    /usr/local/bin/jakewang-backup"
  "backup/jakewang-backup.service            /etc/systemd/system/jakewang-backup.service"
  "backup/jakewang-backup.timer              /etc/systemd/system/jakewang-backup.timer"
  "backup/recipient.txt                      /etc/jakewang-backup/recipient.txt"
)

live_paths=()
for entry in "${files[@]}"; do
  read -r _ live <<<"$entry"
  live_paths+=("$live")
done

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# tar warns about any missing path but still sends the rest; missing files are
# reported below.
if ! ssh -o BatchMode=yes -o ConnectTimeout=15 "$host" \
    tar -cf - "${live_paths[@]}" 2>/dev/null | tar -xf - -C "$tmp" 2>/dev/null; then
  if [ -z "$(ls -A "$tmp")" ]; then
    echo "Could not fetch anything from $host (SSH failed?)" >&2
    exit 2
  fi
fi

status=0
for entry in "${files[@]}"; do
  read -r repo live <<<"$entry"
  fetched="$tmp${live}"
  if [ ! -f "$fetched" ]; then
    echo "MISSING  $live"
    status=1
  elif diff -u --label "repo: deploy/$repo" --label "live: $live" \
      "$here/$repo" "$fetched"; then
    echo "same     $live"
  else
    status=1
  fi
done
exit "$status"
