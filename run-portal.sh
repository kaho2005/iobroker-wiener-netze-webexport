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
    if [[ $arg == --debug || $arg == --debug-page ]]; then
        umask 077
        debug_dir=${WN_EXPORT_DEBUG_DIR:-/root/.config/wn-export/debug}
        mkdir -p -- "$debug_dir"
        stamp=$(TZ=Europe/Vienna date +%Y-%m-%dT%H%M%S)
        debug_log=$(mktemp --suffix=.log "$debug_dir/portal-$stamp-XXXXXX")
        encoded_image="${debug_log%.log}.base64"
        image="${debug_log%.log}.png"
        status=0
        "${podman_command[@]}" < "$config" 2>&1 \
          | awk -v encoded="$encoded_image" '
              /^PORTAL_SCREENSHOT / { print substr($0, length("PORTAL_SCREENSHOT ") + 1) > encoded; next }
              { print; fflush() }
            ' \
          | tee -a -- "$debug_log" \
          | awk '!/^DEBUG / { print; fflush() }' || status=$?
        if [[ -s $encoded_image ]]; then
            if base64 --decode -- "$encoded_image" > "$image"; then
                printf 'Portal screenshot: %s\n' "$image"
            else
                rm -f -- "$image"
            fi
            rm -f -- "$encoded_image"
        fi
        printf 'Exit status: %s\n' "$status" >> "$debug_log"
        printf 'Debug log: %s\n' "$debug_log"
        exit "$status"
    fi
done

exec "${podman_command[@]}" < "$config"
