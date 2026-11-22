#!/usr/bin/env bash
# Delete generated labs, only inside this repository's labs/ folder.
#
#   ./scripts/del_lab.sh dos_lab                 a lab by name (labs/dos_lab)
#   ./scripts/del_lab.sh labs/dos_lab mitigation  several labs, by name or path
#   ./scripts/del_lab.sh --all                   every lab under labs/
#   ./scripts/del_lab.sh --yes dos_lab           do not ask for confirmation
#
# A folder is deleted only if it lies inside labs/, contains lab.conf and the
# lab is not running. The list is shown and confirmed before anything is
# removed. Nothing runs with sudo.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
LABS="$ROOT/labs"
ASSUME_YES=0
ALL=0
TARGETS=()

usage() {
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
}
die() { printf '[ERROR] %s\n' "$*" >&2; exit 1; }

for arg in "$@"; do
    case "$arg" in
        -y|--yes) ASSUME_YES=1 ;;
        --all) ALL=1 ;;
        -h|--help) usage; exit 0 ;;
        -*) die "unknown option: $arg (see --help)" ;;
        *) TARGETS+=("$arg") ;;
    esac
done

[[ -d "$LABS" ]] || die "no labs/ folder in $ROOT: nothing to delete."
LABS_REAL="$(cd "$LABS" && pwd -P)"

if (( ALL )); then
    (( ${#TARGETS[@]} == 0 )) || die "use either --all or lab names, not both."
    shopt -s nullglob
    for dir in "$LABS_REAL"/*/; do
        [[ -f "$dir/lab.conf" ]] && TARGETS+=("${dir%/}")
    done
    shopt -u nullglob
    (( ${#TARGETS[@]} > 0 )) || { echo "No labs found in $LABS_REAL."; exit 0; }
fi
(( ${#TARGETS[@]} > 0 )) || { usage; exit 1; }

# Resolve every target to a real path inside labs/ before deleting anything.
RESOLVED=()
for target in "${TARGETS[@]}"; do
    if [[ -d "$target" ]]; then
        dir="$(cd "$target" && pwd -P)"
    elif [[ -d "$LABS_REAL/$target" ]]; then
        dir="$(cd "$LABS_REAL/$target" && pwd -P)"
    else
        die "lab not found: $target"
    fi
    [[ "$dir" == "$LABS_REAL"/* ]] || die "refusing to delete $dir: it is not inside $LABS_REAL"
    [[ -f "$dir/lab.conf" ]] || die "refusing to delete $dir: it has no lab.conf, so it is not a generated lab"
    if command -v kathara >/dev/null 2>&1; then
        if ! kathara linfo -d "$dir" 2>/dev/null | grep -q "No Devices Found"; then
            die "lab $(basename "$dir") is running or its state is unknown: stop it first with ./scripts/stop.sh $dir"
        fi
    fi
    RESOLVED+=("$dir")
done

echo "These labs will be deleted:"
printf '  %s\n' "${RESOLVED[@]}"
if (( ! ASSUME_YES )); then
    [[ -t 0 ]] || die "no terminal to confirm: rerun with --yes."
    read -r -p "Delete them? [y/N] " answer
    [[ "$answer" == "y" || "$answer" == "Y" ]] || { echo "Nothing deleted."; exit 0; }
fi

failed=0
for dir in "${RESOLVED[@]}"; do
    if rm -rf -- "$dir"; then
        echo "Deleted $dir"
    else
        echo "[ERROR] could not delete $dir (files owned by another user?)." >&2
        echo "        Check its contents, then remove it yourself, e.g.: sudo rm -rf -- '$dir'" >&2
        failed=1
    fi
done
exit "$failed"
