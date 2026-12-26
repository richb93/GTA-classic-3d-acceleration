#!/bin/sh
# Run on a modern build machine. Only the resulting EXE goes on Windows 95/98.
set -eu
if test "$#" != 4; then
    echo 'Usage: sh build.sh "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE NEW_PATCHER.EXE' >&2
    exit 2
fi
if test -e "$4" || test -L "$4"; then echo 'Choose a new output file.' >&2; exit 1; fi
src=$(cd "$(dirname "$0")" && pwd)
: "${CC:=i686-w64-mingw32-clang}"
: "${WINDRES:=$(dirname "$(command -v "$CC")")/i686-w64-mingw32-windres}"
: "${PYTHON:=python3}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
"$PYTHON" -B "$src/delta.py" "$1" "$2" "$3" "$tmp/data"
(
    cd "$src"
    "$WINDRES" -i patch.rc -O coff -o "$tmp/patch.o"
)
(
    cd "$tmp/data"
    "$CC" -march=i486 -c "$src/streams.s" -o "$tmp/streams.o"
    "$CC" -std=c11 -Wall -Wextra -Werror -O2 -march=i486 -mno-sse -mfpmath=387 \
        -ffreestanding -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables \
        -nostdlib -I. -Wl,--entry,_start@0,--subsystem,windows:4.0 \
        -Wl,--major-os-version,4,--minor-os-version,0,--no-insert-timestamp \
        -Wl,--disable-dynamicbase,--image-base,0x400000,--gc-sections,-s \
        "$src/patcher.c" "$tmp/streams.o" "$tmp/patch.o" -lkernel32 -luser32 -lcomdlg32 \
        -o "$tmp/GTAPATCH.EXE"
)
(set -C; cat "$tmp/GTAPATCH.EXE" > "$4")
echo "Created $4"
