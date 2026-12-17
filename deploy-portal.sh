#!/bin/bash
set -euo pipefail

repo=$(git -C "$(dirname -- "$0")" rev-parse --show-toplevel)
commit=$(git -C "$repo" rev-parse HEAD)
image="localhost/wn-export:${commit:0:12}"
base_image=localhost/wn-export:d4fd48a
config_dir=/root/.config/wn-export
launcher="$config_dir/run-portal"

if [[ ! -x $launcher ]]; then
    printf 'Missing executable launcher: %s\n' "$launcher" >&2
    exit 1
fi

stage=$(mktemp -d)
replacement=
cleanup() {
    rm -rf -- "$stage"
    if [[ -n $replacement ]]; then
        rm -f -- "$replacement"
    fi
}
trap cleanup EXIT

if ! podman image exists "$image"; then
    if ! podman image exists "$base_image"; then
        printf 'Missing local base image: %s\n' "$base_image" >&2
        exit 1
    fi
    git -C "$repo" archive "$commit" importer.py portal.py webexport.py | tar -xf - -C "$stage"
    printf 'FROM %s\nCOPY importer.py portal.py webexport.py /app/\n' "$base_image" > "$stage/Containerfile"
    podman build --pull=never -t "$image" "$stage"
fi
podman run --rm --pull=never "$image" --help >/dev/null

exec 9> "$config_dir/portal.lock"
flock 9
replacement=$(mktemp "$launcher.XXXXXX")
git -C "$repo" show "$commit:run-portal.sh" | sed "s|@PORTAL_IMAGE@|$image|g" > "$replacement"
chmod --reference="$launcher" -- "$replacement"
bash -n "$replacement"
if cmp -s -- "$launcher" "$replacement"; then
    printf 'Already configured to use %s.\n' "$image"
    exit 0
fi

backup="$launcher.before-${commit:0:12}"
if [[ ! -e $backup ]]; then
    cp -a -- "$launcher" "$backup"
fi
mv -f -- "$replacement" "$launcher"
replacement=
printf 'Updated run-portal to %s. The next scheduled run will use it.\n' "$image"
