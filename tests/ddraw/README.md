# Standalone DirectDraw display checks

Use Python 3.9 or newer, Unicorn 2.1.4 and LLVM-MinGW with the i686 compiler.
From the directory containing `src` and `tests`, run

```sh
python3 -m pip install unicorn==2.1.4
CC=i686-w64-mingw32-clang python3 -B tests/ddraw/verify_dd.py
```

Set `CC` to the complete compiler path if needed. Leave Python assertions
enabled. The test builds a temporary Win32 DLL from `probe.c` and the actual
`src/ddraw/dddevice.inc`. It runs the x86 code in Unicorn. The test needs
neither GTA files nor a Windows installation and leaves no compiled files.

Expect one PASS line per resolution. Each run checks both RGB565 and RGB555
against all 65,536 input colours, four pitch and alignment combinations,
pixel guards, row padding, invalid mappings and the software screen clear.
The mock driver also runs 60 cases per resolution. These cover exclusive
mode, enumeration failures, the two-surface flip chain, the single primary
surface after a video-memory allocation failure, allocation size,
vertical blank waits, unsupported waits, lost surfaces during a wait,
partial setup failures, locked shutdown, rejected fast paths, bad
descriptors, lost surfaces, recovery flags and cleanup.

The probe stubs the texture pools and drawing routines. It checks that a
failed frame requests recovery. It does not run the game's message pump,
measure performance or verify a real display driver. Use the game integration
tests and a Win9x machine or emulator for those checks.

The optional command `python3 -B tests/ddraw/count_copy.py path/to/M13`
compares RGB565 to RGB555 conversion against a separate M13 source
package. It uses the same compiler flags and wrapper for each build.
For a 640x480 frame, Clang 23.1.7 generated 2,318,521 guest instructions
in the M13 probe and 1,267,344 in this version with 1,280-byte rows.
With 1,312-byte rows the current result is 1,282,203. These counts
include the call wrapper and exclude the display driver and scene draw.
RGB565 displays continue to use a direct copy.
