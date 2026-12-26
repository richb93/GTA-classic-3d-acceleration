"""Build an isolated i486 probe and run it under Unicorn with a synthetic driver."""
import os
import struct
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_EIP, UC_X86_REG_ESP

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / 'src/ddraw'
MODES = [(512, 384), (640, 480), (800, 600), (1024, 768)]
RGB565 = (32, 64, 0, 16, 0xf800, 0x7e0, 31, 0)
RGB555 = (32, 64, 0, 16, 0x7c00, 0x3e0, 31, 0)
IID_DD4 = UUID('9c59509a-39bd-11d1-8c4a-00c04fd930c5').bytes_le
STACK, END, API, CALLBACK = 0x240000, 0x250000, 0x290000, 0x2a0000
DD1, DD4, FRONT, BACK = 0x270000, 0x271000, 0x272000, 0x273000
SCREEN, VIDEO = 0x300000, 0x600000
HWND = 0x4444


def build():
    cc = os.environ.get("CC", "i686-w64-mingw32-clang")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "probe.dll"
        subprocess.run([
            cc, "-I", str(SRC), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
            "-march=i486", "-mno-sse", "-mfpmath=387", "-mstackrealign",
            "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables",
            "-ffreestanding", "-fdata-sections", "-nostdlib", "-shared",
            "-Wl,--entry,_DllMain@12", "-Wl,--subsystem,windows:4.0",
            "-Wl,--image-base,0x10000000", "-Wl,-s,--gc-sections",
            "-o", str(out), str(HERE / "probe.c"), "-lkernel32", "-lddraw",
        ], check=True)
        return out.read_bytes()


def words(*values):
    return struct.pack('<%dI' % len(values), *values)


class Driver:
    """Only implement the DirectDraw 4 methods and Win32 calls needed here."""

    def __init__(self):
        self.u = Uc(UC_ARCH_X86, UC_MODE_32)
        self.u.mem_map(0x100000, 0x900000)
        self.imports = {}
        self.exports = {}
        self.load_probe(build())
        self.u.hook_add(UC_HOOK_CODE, self.hook, begin=API, end=API + 0xfff)
        # Each entry is a COM slot number, method name, and stdcall arity.
        for obj, methods in [
            (DD1, [(0, 'Query', 3)]),
            (DD4, [(6, 'Surface', 4), (8, 'Enum', 5), (19, 'Restore', 1),
                   (20, 'Exclusive', 3), (21, 'SetMode', 6), (22, 'WaitBlank', 3)]),
            (FRONT, [(11, 'Flip', 3), (12, 'GetBack', 3),
                     (21, 'Format', 2), (25, 'Lock', 5), (32, 'Unlock', 2)]),
            (BACK, [(21, 'Format', 2), (25, 'Lock', 5), (32, 'Unlock', 2)]),
        ]:
            self.put(obj, obj + 0x100)
            for i, name, n in methods + [(2, 'Release', 1)]:
                self.put(obj + 0x100 + 4*i, self.stub(name, n))

    def get(self, addr):
        return int.from_bytes(self.u.mem_read(addr, 4), 'little')

    def put(self, addr, *values):
        self.u.mem_write(addr, words(*values))

    def string(self, addr):
        return bytes(self.u.mem_read(addr, 64)).split(b'\0', 1)[0].decode('ascii')

    def stub(self, name, n):
        addr = API + len(self.imports)*16
        self.imports[addr] = (name, n)
        self.u.mem_write(addr, b'\xc2' + struct.pack('<H', 4*n))
        return addr

    def load_probe(self, data):
        """Map our freestanding PE32 DLL at its linked base. Never load it natively."""
        pe = struct.unpack_from('<I', data, 60)[0]
        assert data[pe:pe+6] == b'PE\0\0\x4c\x01'
        opt = pe + 24
        base = struct.unpack_from('<I', data, opt+28)[0]
        size, header = struct.unpack_from('<II', data, opt+56)
        self.u.mem_map(base, (size+4095) & ~4095)
        self.u.mem_write(base, data[:header])
        for i in range(struct.unpack_from('<H', data, pe+6)[0]):
            rva, n, pos = struct.unpack_from('<III', data, opt+224+40*i+12)
            if n:
                self.u.mem_write(base+rva, data[pos:pos+n])
        exp = base + self.get(base+opt+96)
        for i in range(self.get(exp+24)):
            name = self.string(base + self.get(base + self.get(exp+32) + 4*i))
            ordinal = self.get(base + self.get(exp+36) + 2*i) & 65535
            self.exports[name] = base + self.get(base + self.get(exp+28) + 4*ordinal)
        imp = base + self.get(base+opt+104)
        libs = {'KERNEL32.DLL': {'VirtualAlloc': 4, 'VirtualFree': 3},
                'DDRAW.DLL': {'DirectDrawCreate': 3}}
        while self.get(imp+12):
            table = libs[self.string(base + self.get(imp+12)).upper()]
            source = base + (self.get(imp) or self.get(imp+16))
            dest = base + self.get(imp+16)
            while self.get(source):
                name = self.string(base + self.get(source) + 2)
                self.put(dest, self.stub(name, table[name]))
                source += 4
                dest += 4
            imp += 20

    def call(self, name, *args):
        self.u.reg_write(UC_X86_REG_ESP, STACK)
        self.put(STACK, END, *args)
        self.u.emu_start(self.exports[name], END, count=50_000_000)
        assert self.u.reg_read(UC_X86_REG_EIP) == END
        assert self.u.reg_read(UC_X86_REG_ESP) == STACK + 4
        return self.u.reg_read(UC_X86_REG_EAX)

    def enumerate(self, callback):
        """Run the real x86 mode callback, including a partial failure case."""
        desc = 0x27c000
        code = bytearray()
        for w, h in MODES:
            self.put(desc, 124, 0x100f, h, w)
            self.put(desc+72, *self.fmt)
            code += b'\x6a\x00\x68' + words(desc)
            code += b'\xb8' + words(callback) + b'\xff\xd0'
            desc += 128
            if self.fail == 'Enum':
                break
        code += b'\xb8' + words(0x887601c2 if self.fail == 'Enum' else 0)
        code += b'\xc2\x14\x00'
        # Keep the failing and complete callback programs in separate
        # locations. Unicorn may retain translated code at the old address.
        entry = CALLBACK + (256 if self.fail == 'Enum' else 0)
        self.u.mem_write(entry, bytes(code))
        self.u.reg_write(UC_X86_REG_EIP, entry)

    def hook(self, u, addr, size, context):
        name, n = self.imports[addr]
        sp = u.reg_read(UC_X86_REG_ESP)
        a = struct.unpack('<%dI' % n, u.mem_read(sp+4, n*4))
        if name == 'Exclusive' and a[2] & 8:
            name = 'Normal'
        self.calls.append(name)
        reject = self.fail in ('RefuseFast', 'SingleNoHint') and (
            (name == 'Lock' and a[3] & 32) or (name == 'Flip' and a[2] & 8))
        single = self.fail.startswith('Single')
        target = FRONT if single else BACK
        error = (name == self.fail or reject or
                 (single and self.fail == 'Single'+name and name != 'Surface'))
        hr = 0
        if error and name != 'VirtualAlloc':
            hr = 0x80070057 if reject else 0x887601c2
        if name == 'DirectDrawCreate':
            assert a[0] == a[2] == 0
            if not error:
                self.put(a[1], DD1)
                self.live.add(DD1)
        elif name == 'Query':
            assert a[0] == DD1 and u.mem_read(a[1], 16) == IID_DD4
            if not error:
                self.put(a[2], DD4)
                self.live.add(DD4)
        elif name == 'Release':
            assert not self.locked
            self.live.remove(a[0])
        elif name == 'Normal':
            assert self.exclusive and not self.mode_set
            self.exclusive = False
        elif name == 'Exclusive':
            assert a[0] == DD4 and a[1] == HWND and a[2] & 0x1011 == 0x1011
            self.exclusive = not error
        elif name == 'Enum':
            assert a[0] == DD4 and self.exclusive and not any(a[1:4])
            return self.enumerate(a[4])
        elif name == 'SetMode':
            assert a == (DD4, self.w, self.h, 16, 0, 0) and self.exclusive
            self.mode_set = not error
        elif name == 'Restore':
            assert self.mode_set and self.exclusive and not self.allocated
            assert not (self.live & {FRONT, BACK})
            self.mode_set = False
        elif name == 'Surface':
            assert a[0] == DD4 and not a[3] and self.mode_set
            assert self.get(a[1]) == 124
            if self.calls.count(name) == 1:
                assert self.get(a[1]+20) == 1
                assert self.get(a[1]+104) == 0x4218  # No DDSCAPS_3DDEVICE.
                if single:
                    error = True
                    hr = 0x8876017c  # DDERR_OUTOFVIDEOMEMORY
            else:
                assert single and self.calls.count(name) == 2
                assert self.get(a[1]+4) == 1 and self.get(a[1]+20) == 0
                assert self.get(a[1]+104) == 0x200
                if self.fail == 'SingleSurface':
                    error = True
                    hr = 0x8876017c
            if not error:
                self.put(a[2], FRONT)
                self.live.add(FRONT)
        elif name == 'GetBack':
            assert a[0] == FRONT and self.get(a[1]) == 4
            if not error:
                self.put(a[2], BACK)
                self.live.add(BACK)
        elif name == 'Format':
            assert a[0] == target and self.get(a[1]) == 32
            if not error:
                self.put(a[1], *self.fmt)
                if self.fail == 'BadFormat':
                    self.put(a[1]+12, 32)
        elif name == 'VirtualAlloc':
            assert not self.allocated and a == (0, self.w*self.h*2+8192, 0x3000, 4)
            if not error:
                self.allocated = True
                hr = SCREEN
        elif name == 'VirtualFree':
            assert self.allocated and a == (SCREEN, 0, 0x8000)
            self.allocated = False
            hr = 1
        elif name == 'WaitBlank':
            assert single and self.allocated and not self.locked
            assert a == (DD4, 1, 0) and self.mode_set and self.exclusive
            if self.fail == 'SingleUnsupported':
                hr = 0x80004001  # E_NOTIMPL
        elif name == 'Lock':
            assert self.allocated and not self.locked and a[0] == target
            assert not a[1] and a[3] in (1, 33) and self.get(a[2]) == 124 and not a[4]
            if not error:
                self.locked = True
                self.put(a[2], 124, 0x180f,
                         self.h - (self.fail == 'BadHeight'),
                         self.w - (self.fail == 'BadWidth'),
                         2*self.w + (-2 if self.fail == 'BadPitch' else 32))
                self.put(a[2]+36, VIDEO)
        elif name == 'Unlock':
            assert self.locked and a == (target, 0)
            self.locked = False
        elif name == 'Flip':
            assert not self.locked and a[0] == FRONT and not a[1] and a[2] in (1, 9)
        else:
            raise AssertionError(name)
        u.reg_write(UC_X86_REG_EAX, hr)

    def lifecycle(self, w, h):
        """Verify resource balances after each normal close and failure."""
        opens = ('DirectDrawCreate', 'Query', 'Exclusive', 'SetMode', 'Surface',
                 'GetBack', 'Format', 'BadFormat', 'VirtualAlloc', 'DrawInit', 'PoolInit')
        presents = ('Lock', 'BadPitch', 'BadWidth', 'BadHeight', 'Unlock', 'Flip')
        expected = {'NormalRun': 0x10f, 'RefuseFast': 0x10f, 'Enum': 0x102,
                    'CloseLocked': 0x30f, 'SingleOK': 0x10f, 'SingleNoHint': 0x10f,
                    'SingleSurface': 0, 'SingleFormat': 0,
                    'SingleLock': 0x20f, 'SingleUnlock': 0x20f,
                    'SingleWaitBlank': 0x20f, 'SingleUnsupported': 0x10f, 'SingleSync': 0x10f}
        expected.update(dict.fromkeys(opens, 0))
        expected.update(dict.fromkeys(presents, 0x20f))
        self.w, self.h = w, h
        for fmt in (RGB565, RGB555):
            self.fmt = fmt
            for fail, result in expected.items():
                self.fail = fail
                self.calls = []
                self.live = set()
                self.allocated = self.locked = self.exclusive = self.mode_set = False
                action = {'DrawInit': 1, 'PoolInit': 2, 'CloseLocked': 3}.get(fail, 0)
                if fail in ('SingleSync','SingleWaitBlank','SingleUnsupported'):
                    action = 4
                got = self.call('display', HWND, w, h, action)
                assert not (self.live or self.locked or self.allocated or
                            self.exclusive or self.mode_set), (fail, self.calls)
                assert got == result, (fail, hex(got), hex(result), self.calls)
                if fail == 'RefuseFast':
                    assert self.calls.count('Lock') == 3 and self.calls.count('Flip') == 3
                if fail.startswith('Single'):
                    assert self.calls.count('Surface') == 2
                    assert 'GetBack' not in self.calls and 'Flip' not in self.calls
                    waits = {'SingleSync': 2, 'SingleWaitBlank': 1, 'SingleUnsupported': 1}
                    assert self.calls.count('WaitBlank') == waits.get(fail, 0)
                    if fail == 'SingleWaitBlank':
                        assert 'Lock' not in self.calls
                    elif fail in waits:
                        assert self.calls.index('WaitBlank') < self.calls.index('Lock')
                        assert self.calls.count('Unlock') == 2
                    if fail == 'SingleNoHint':
                        assert self.calls.count('Lock') == 3
                if fail in ('BadPitch', 'BadWidth', 'BadHeight', 'Unlock'):
                    assert self.calls.count('Unlock') == 1 and 'Flip' not in self.calls
        return 2*len(expected)


def pixels(driver, w, h):
    # Independent reference. In 555 drop only the low green bit.
    count = w*h
    src = struct.pack('<65536H', *range(65536))
    conv = struct.pack('<65536H', *((((x >> 6) << 5) | (x & 31)) for x in range(65536)))
    copies = (count+65535)//65536
    data, converted = (src*copies)[:2*count], (conv*copies)[:2*count]
    u = driver.u
    u.mem_write(SCREEN-8, b'Z'*8 + data + b'Z'*8)
    for mode, source in enumerate((data, converted)):
        for pad, off in [(0, 0), (32, 0), (2, 0), (0, 2)]:
            pitch = w*2 + pad
            u.mem_write(VIDEO-8, b'Q'*(pitch*h+32))
            assert driver.call('copy_pixels', SCREEN, w, h, mode, VIDEO+off, pitch) == 1
            rows = (source[x:x+2*w] + b'Q'*pad for x in range(0, 2*count, 2*w))
            expected = b'Q'*(off+8) + b''.join(rows) + b'Q'*(24-off)
            assert bytes(u.mem_read(VIDEO-8, pitch*h+32)) == expected, (mode, pitch, off)
    for pitch, address in [(w*2-2, VIDEO), (w*2+1, VIDEO), (w*2, VIDEO+1),
                           (0, VIDEO), (w*2, 0), (w*2, 0xffffff00)]:
        assert driver.call('copy_pixels', SCREEN, w, h, 0, address, pitch) == 0
    assert bytes(u.mem_read(SCREEN-8, 2*count+16)) == b'Z'*8 + data + b'Z'*8
    assert driver.call('clear_pixels', SCREEN, w, h) == 1
    assert bytes(u.mem_read(SCREEN-8, 2*count+16)) == b'Z'*8 + bytes(2*count) + b'Z'*8


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled (omit -O).')
    driver = Driver()
    for w, h in MODES:
        pixels(driver, w, h)
        runs = driver.lifecycle(w, h)
        print(f'PASS {w}x{h}: 565/555 pixels, pitches, guards, clear and {runs} driver cases')
