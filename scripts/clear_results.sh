#!/usr/bin/env bash
# Delete saved measurements, only inside this repository's results/ and logs/.
#
#   ./scripts/clear_results.sh dos_lab        results/dos_lab and logs/dos_lab
#   ./scripts/clear_results.sh --all          the whole results/ and logs/ folders
#   ./scripts/clear_results.sh --yes dos_lab  do not ask for confirmation
#
# The folders are listed and confirmed before anything is removed. Copy the
# measurements you want to keep elsewhere first.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
ASSUME_YES=0
ALL=0
LABS=()

usage() {
    sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
}
die() { printf '[ERROR] %s\n' "$*" >&2; exit 1; }

for arg in "$@"; do
    case "$arg" in
        -y|--yes) ASSUME_YES=1 ;;
        --all) ALL=1 ;;
        -h|--help) usage; exit 0 ;;
        -*) die "unknown option: $arg (see --help)" ;;
        *) LABS+=("$arg") ;;
    esac
done

TARGETS=()
if (( ALL )); then
    (( ${#LABS[@]} == 0 )) || die "use either --all or lab names, not both."
    for dir in "$ROOT/results" "$ROOT/logs"; do
        [[ -d "$dir" ]] && TARGETS+=("$dir")
    done
else
    (( ${#LABS[@]} > 0 )) || { usage; exit 1; }
    for lab in "${LABS[@]}"; do
        # A lab name, never a path: no slashes, no "..".
        [[ "$lab" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ && "$lab" != *..* ]] || die "invalid lab name: $lab"
        for dir in "$ROOT/results/$lab" "$ROOT/logs/$lab"; do
            [[ -d "$dir" ]] && TARGETS+=("$dir")
        done
    done
fi
(( ${#TARGETS[@]} > 0 )) || { echo "Nothing to delete."; exit 0; }

echo "These folders will be deleted:"
printf '  %s\n' "${TARGETS[@]}"
if (( ! ASSUME_YES )); then
    [[ -t 0 ]] || die "no terminal to confirm: rerun with --yes."
    read -r -p "Delete them? [y/N] " answer
    [[ "$answer" == "y" || "$answer" == "Y" ]] || { echo "Nothing deleted."; exit 0; }
fi

for dir in "${TARGETS[@]}"; do
    rm -rf -- "$dir"
    echo "Deleted $dir"
done
