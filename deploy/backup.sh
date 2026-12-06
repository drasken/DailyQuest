#!/bin/sh
# Nightly backup of the DailyQuestRPG database (run by dailyquest-backup.timer).
#
# Takes a consistent snapshot inside the running container with SQLite's
# backup API (`python -m app.admin backup`), copies it out, and keeps the
# newest $DQ_BACKUP_KEEP copies. Never `cp` the live WAL database directly.
# Then purges expired sessions and inactive Guests (`python -m app.admin
# purge`), after the backup so a purge never runs without a fresh copy.
#
# Settings (environment, all optional):
#   DQ_BACKUP_DIR     where backups go          (default: ~/dailyquest-backups)
#   DQ_BACKUP_KEEP    how many to keep          (default: 14, matches the privacy page)
#   DQ_BACKUP_MIRROR  a second directory, ideally another disk; each new
#                     backup is also copied there and pruned the same way
set -eu

CONTAINER=dailyquest
BACKUP_DIR="${DQ_BACKUP_DIR:-$HOME/dailyquest-backups}"
KEEP="${DQ_BACKUP_KEEP:-14}"
MIRROR="${DQ_BACKUP_MIRROR:-}"
STAMP=$(date +%Y-%m-%d-%H%M)
NAME="dailyquest-$STAMP.db"
TMP="/app/data/.backup-$STAMP.db"

cleanup() { podman exec "$CONTAINER" rm -f "$TMP" >/dev/null 2>&1 || true; }
trap cleanup EXIT

prune() {  # keep the newest $KEEP backups in directory $1
    ls -1t "$1"/dailyquest-*.db 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
        rm -f -- "$old"
    done
}

umask 077
mkdir -p "$BACKUP_DIR"

podman exec "$CONTAINER" python -m app.admin backup "$TMP"
podman cp "$CONTAINER:$TMP" "$BACKUP_DIR/$NAME"
chmod 600 "$BACKUP_DIR/$NAME"
prune "$BACKUP_DIR"
echo "backup ok: $BACKUP_DIR/$NAME"

if [ -n "$MIRROR" ]; then
    mkdir -p "$MIRROR"
    cp -- "$BACKUP_DIR/$NAME" "$MIRROR/$NAME"
    prune "$MIRROR"
    echo "mirrored to $MIRROR/$NAME"
fi

podman exec "$CONTAINER" python -m app.admin purge
