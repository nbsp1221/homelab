#!/bin/bash
set -euo pipefail

# apt-mark may qualify a held package name with its architecture.
held_packages=$(apt-mark showhold | cut -d: -f1)
upgrades=()
for package in "$@"; do
    status=$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null) || continue
    if [[ $status == installed ]] && ! grep -Fxq -- "$package" <<< "$held_packages"; then
        upgrades+=("$package")
    fi
done

if (( ${#upgrades[@]} )); then
    export DEBIAN_FRONTEND=noninteractive
    apt-get install -y --only-upgrade --no-remove "${upgrades[@]}"
fi
