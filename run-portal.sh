#!/bin/bash
set -euo pipefail
. /root/.config/wn-export/portal.env

config=/root/wn-export/config.ini
podman_command=(/usr/bin/podman run --rm --pull=never --interactive
  --network=host --cap-drop=ALL --security-opt=no-new-privileges
  --env=WN_USERNAME --env=WN_PASSWORD
  --env=INFLUX_USERNAME --env=INFLUX_PASSWORD
  @PORTAL_IMAGE@ "$@")

for arg in "$@"; do
    if [[ $arg == --debug ]]; then
        umask 077
        debug_dir=${WN_EXPORT_DEBUG_DIR:-/root/.config/wn-export/debug}
        mkdir -p -- "$debug_dir"
        stamp=$(TZ=Europe/Vienna date +%Y-%m-%dT%H%M%S)
        debug_log=$(mktemp --suffix=.log "$debug_dir/portal-$stamp-XXXXXX")
        status=0
        "${podman_command[@]}" < "$config" 2>&1 \
          | tee -a -- "$debug_log" \
          | awk '!/^DEBUG / { print; fflush() }' || status=$?
        printf 'Exit status: %s\n' "$status" >> "$debug_log"
        printf 'Debug log: %s\n' "$debug_log"
        exit "$status"
    fi
done

exec "${podman_command[@]}" < "$config"
