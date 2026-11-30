#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repository="$root/vehicle_mtmc"
patches="$root/mac_demo/patches"
version=39c2f2fe1f623d28783c29a3b8c5822efa9467dc

if [ -e "$repository" ] || [ -L "$repository" ]; then
    if [ "$(git -C "$repository" rev-parse HEAD 2>/dev/null)" = "$version" ] &&
        git -C "$repository" apply --reverse --check "$patches/vehicle_mtmc.patch" &&
        git -C "$repository/reid/vehicle_reid" apply --reverse --check "$patches/vehicle_reid.patch"; then
        printf '%s\n' 'Závislosť vehicle_mtmc je pripravená.'
        exit 0
    fi
    printf '%s\n' 'Existujúci priečinok vehicle_mtmc obsahuje inú verziu. Presuň ho pred inštaláciou.' >&2
    exit 1
fi

temporary=$(mktemp -d "$root/.upstream.XXXXXXXX")
trap 'rm -rf -- "$temporary"' EXIT
checkout="$temporary/vehicle_mtmc"
git clone --quiet --no-tags https://github.com/regob/vehicle_mtmc.git "$checkout"
git -C "$checkout" checkout --quiet --detach "$version"
git -C "$checkout" submodule update --init --recursive --depth 1
git -C "$checkout" apply "$patches/vehicle_mtmc.patch"
git -C "$checkout/reid/vehicle_reid" apply "$patches/vehicle_reid.patch"
mv "$checkout" "$repository"
printf '%s\n' 'Závislosť vehicle_mtmc je pripravená.'
