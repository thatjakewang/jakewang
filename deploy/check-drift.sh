#!/usr/bin/env bash
# Compare the server config files in deploy/ with what is live on the Droplet.
# Read-only. Exits 1 if anything differs or is missing.
#
#   deploy/check-drift.sh [--sudo] [user@host]      (default: jake@152.42.180.40)
#
# Root cannot log in over SSH, so this logs in as an ordinary user. One
# connection tars back every file that user can read. Files only root can read
# (the sudoers rule) are skipped unless you pass --sudo, which opens a second,
# interactive connection, asks for your sudo password on the Droplet and
# compares their SHA-256 hashes.
#
# At most two connections on purpose: the Droplet rate-limits new SSH
# connections, and a connection per file was enough to get locked out for a
# while.
set -uo pipefail

use_sudo=0
host=""
for arg in "$@"; do
  case "$arg" in
    --sudo) use_sudo=1 ;;
    -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "Unknown option: $arg" >&2; exit 2 ;;
    *) host="$arg" ;;
  esac
done
host="${host:-jake@152.42.180.40}"
here="$(cd "$(dirname "$0")" && pwd)"

# repo file (under deploy/)                 live path on the Droplet
files=(
  "nginx/jakewang                            /etc/nginx/sites-available/jakewang"
  "systemd/jakewang.service                  /etc/systemd/system/jakewang.service"
  "systemd/jakewang.service.d/run-as.conf    /etc/systemd/system/jakewang.service.d/run-as.conf"
  "backup/jakewang-backup                    /usr/local/bin/jakewang-backup"
  "backup/jakewang-backup.service            /etc/systemd/system/jakewang-backup.service"
  "backup/jakewang-backup.timer              /etc/systemd/system/jakewang-backup.timer"
  "backup/recipient.txt                      /etc/jakewang-backup/recipient.txt"
)
# Readable by root only (sudoers files are mode 440): checked with --sudo.
root_files=(
  "sudoers/jakewang-deploy                   /etc/sudoers.d/jakewang-deploy"
)

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1   # macOS
  fi
}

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

if [ "$use_sudo" -eq 0 ]; then
  for entry in "${root_files[@]}"; do
    read -r _ live <<<"$entry"
    echo "skipped  $live (root only; rerun with --sudo to check it)"
  done
  exit "$status"
fi

root_paths=()
for entry in "${root_files[@]}"; do
  read -r _ live <<<"$entry"
  root_paths+=("$live")
done

# -t so sudo can ask for the password. Everything the remote side prints,
# sudo's prompt included, then arrives on ssh's stdout: tee shows it on this
# terminal as it comes, and the copy is parsed below. The remote terminal turns
# line endings into CRLF, hence the tr.
echo "Checking root-only files; sudo on $host may ask for your password."
out="$(ssh -t -o ConnectTimeout=15 "$host" sudo sha256sum "${root_paths[@]}" \
  | tee /dev/tty | tr -d '\r')"

for entry in "${root_files[@]}"; do
  read -r repo live <<<"$entry"
  want="$(sha256 "$here/$repo")"
  got="$(printf '%s\n' "$out" | awk -v p="$live" '$2 == p && $1 ~ /^[0-9a-f]{64}$/ {print $1}')"
  if [ -z "$got" ]; then
    echo "MISSING  $live (or sudo failed)"
    status=1
  elif [ "$got" = "$want" ]; then
    echo "same     $live"
  else
    echo "DIFFERS  $live (see it with: ssh -t $host sudo cat $live)"
    status=1
  fi
done
exit "$status"
