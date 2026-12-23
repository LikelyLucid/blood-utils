#!/bin/sh
set -eu

if [ "$#" -gt 1 ]; then
    echo "usage: $0 [OUTPUT]" >&2
    exit 2
fi

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
output=${1:-"$here/btar"}
case "$output" in
    /*) ;;
    *) output="$(pwd)/$output" ;;
esac

tmp=$(mktemp "$(dirname -- "$output")/.btar-build.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
cd "$here"
blood build --release -o "$tmp"

# With a Nix Clang wrapper, prefer the libc paired with its ELF interpreter.
if [ "$(uname -s)" = Linux ] && command -v "${PATCHELF:-patchelf}" >/dev/null 2>&1; then
    patchelf=${PATCHELF:-patchelf}
    interpreter=$("$patchelf" --print-interpreter "$tmp")
    case "$interpreter" in
        /nix/store/*)
            runpath=$("$patchelf" --print-rpath "$tmp")
            libc_dir=$(dirname -- "$interpreter")
            case "$runpath" in
                "$libc_dir"|"$libc_dir":*) ;;
                *) "$patchelf" --set-rpath "$libc_dir${runpath:+:$runpath}" "$tmp" ;;
            esac
            ;;
    esac
fi

"$tmp" --version
mv -f -- "$tmp" "$output"
