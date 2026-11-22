#!/usr/bin/env bash
# Compatibility launcher. The simulator implementation lives in scripts/.
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/scripts/simulate.sh" "$@"
