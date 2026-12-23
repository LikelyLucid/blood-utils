#!/bin/sh
set -eu

if [ "$#" -lt 1 ]; then
    echo "usage: $0 CANDIDATE [--gnu PATH]" >&2
    exit 2
fi

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec bwrap --unshare-all --die-with-parent --ro-bind / / --tmpfs /tmp \
    --dev /dev --proc /proc --setenv TMPDIR /tmp -- \
    python3 -B "$here/test_cli.py" "$@"
