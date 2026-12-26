#!/bin/sh
set -eu
cd "$(dirname "$0")"
: "${CC:=i686-w64-mingw32-clang}"
mkdir -p ../gtawin
"$CC" -std=c11 -O2 -Wall -Wextra -Werror -march=i486 -mno-sse -mfpmath=387 \
    -mstackrealign -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables \
    -ffreestanding -fdata-sections -nostdlib -shared -Wl,--entry,_DllMain@12 -Wl,--subsystem,windows:4.0 \
    -Wl,--major-os-version,4,--minor-os-version,0,--no-insert-timestamp,--disable-dynamicbase \
    -Wl,--image-base,0x10000000 -o ../gtawin/GD3D97.DLL renderer.c -lkernel32 -luser32 -lddraw -Wl,-s,--gc-sections
