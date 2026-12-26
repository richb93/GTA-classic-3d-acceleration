"""Count x86 instructions for an isolated RGB565 to RGB555 display copy.

Pass the root of an unpacked M13 full-source package to compare against it.
This uses verify_dd.py's identical calling wrapper and compiler settings for
both runs. No display driver or game is involved.
"""
from pathlib import Path
import sys
import struct

from unicorn import UC_HOOK_CODE
import verify_dd as dd

def measure(root):
    original = dd.SRC
    try:
        dd.SRC = root/'src'/'ddraw'
        if not (dd.SRC/'dddevice.inc').is_file():
            raise SystemExit(f'Missing dddevice.inc under {dd.SRC}')
        probe = dd.Driver()
    finally:
        dd.SRC = original
    instructions = 0
    def code(u, addr, size, context):
        nonlocal instructions
        instructions += 1
    probe.u.hook_add(UC_HOOK_CODE, code)
    values = struct.pack('<65536H', *range(65536))
    converted = struct.pack('<65536H', *(((x >> 6) << 5) | (x & 31) for x in range(65536)))
    w,h = 640,480
    src = (values*5)[:w*h*2]
    expected = (converted*5)[:w*h*2]
    probe.u.mem_write(dd.SCREEN, src)
    results = {}
    for pitch in (w*2,w*2+32):
        instructions = 0
        probe.u.mem_write(dd.VIDEO, b'\xcd'*(pitch*h))
        assert probe.call('copy_pixels', dd.SCREEN, w, h, 1, dd.VIDEO, pitch) == 1
        results[pitch] = instructions
        out = bytes(probe.u.mem_read(dd.VIDEO,pitch*h))
        rows = (expected[y*w*2:(y+1)*w*2]+b'\xcd'*(pitch-w*2) for y in range(h))
        assert out == b''.join(rows)
        assert bytes(probe.u.mem_read(dd.SCREEN,w*h*2)) == src
    return results

if __name__ == '__main__':
    if not __debug__ or len(sys.argv)>2:
        raise SystemExit(__doc__)
    baseline = measure(Path(sys.argv[1]).resolve()) if len(sys.argv)>1 else {}
    current = measure(Path(__file__).resolve().parents[2])
    print('640x480 RGB555 conversion only. Unicorn instruction counts including call overhead.')
    for pitch, count in current.items():
        if baseline:
            first = baseline[pitch]
            print(f'Pitch {pitch} bytes: {first:,} -> {count:,} ({(count/first-1)*100:+.1f}%)')
        else:
            print(f'Pitch {pitch} bytes: {count:,}')
