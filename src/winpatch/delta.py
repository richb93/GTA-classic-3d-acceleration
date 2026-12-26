"""Build the native patch streams. Run with Python 3.10+ and the original EXEs.

Usage: python3 -B delta.py GTA-retail.exe GTA_UK.EXE GTA_61.EXE NEW_DIRECTORY
"""
from hashlib import sha256
from pathlib import Path
from struct import Struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_games as games

WORD = Struct('<I')
LITERAL, SOURCE, BACKREF, ZERO = range(4)
# A copy costs eight bytes. Splitting a literal also costs a four-byte header.
WINDOW = 12
BLANK = bytes(WINDOW)


def encode(source, target):
    """Match aligned source blocks, then try earlier output for new code."""
    indexed = {source[i:i+WINDOW]: i for i in range(0,len(source)-WINDOW+1,4)}
    seen = {}
    stream = bytearray()
    n = len(target)
    pos = literal = shift = 0

    def flush():
        if literal < pos:
            stream.extend(WORD.pack(pos-literal))
            stream.extend(target[literal:pos])

    while pos+WINDOW <= n:
        key = target[pos:pos+WINDOW]
        if key == BLANK:
            op = ZERO
            length = WINDOW
            while pos+length < n and target[pos+length] == 0:
                length += 1
        else:
            # Most unchanged spans have the same shift as their neighbour.
            # Check it even when a repeated key has displaced that entry.
            length = 0
            for data, offset, kind in ((source,pos+shift,SOURCE),
                                        (source,indexed.get(key,-1),SOURCE),
                                        (target,seen.get(key,-1),BACKREF)):
                if offset < 0 or data[offset:offset+WINDOW] != key:
                    continue
                size = WINDOW
                limit = min(len(data)-offset,n-pos)
                while size < limit and data[offset+size] == target[pos+size]:
                    size += 1
                if size > length:
                    op, start, length = kind, offset, size
            seen[key] = pos
            if length == 0:
                pos += 1
                continue

        flush()
        stream.extend(WORD.pack((op << 30) | length))
        if op == SOURCE:
            shift = start-pos
            stream.extend(WORD.pack(start))
        elif op == BACKREF:
            stream.extend(WORD.pack(pos-start))
        pos += length
        literal = pos

    pos = n
    flush()
    return bytes(stream)


def decode(source, stream, expected):
    """Validate bounds and simulate the native decoder, including LZ overlap."""
    data = bytearray()
    pos = 0

    def word():
        nonlocal pos
        if pos+4 > len(stream):
            raise ValueError('Truncated patch instruction')
        value = WORD.unpack_from(stream,pos)[0]
        pos += 4
        return value

    while pos < len(stream):
        code = word()
        op, length = code >> 30, code & 0x3fffffff
        if not length or len(data)+length > expected:
            raise ValueError('Invalid command length')
        if op == LITERAL:
            if pos+length > len(stream):
                raise ValueError('Truncated literal')
            data.extend(stream[pos:pos+length])
            pos += length
        elif op == SOURCE:
            offset = word()
            if offset+length > len(source):
                raise ValueError('Source overrun')
            data.extend(source[offset:offset+length])
        elif op == BACKREF:
            distance = word()
            if not 0 < distance <= len(data):
                raise ValueError('Invalid copy distance')
            for _ in range(length):
                data.append(data[-distance])
        else:
            data.extend(bytes(length))
    if len(data) != expected:
        raise ValueError('Short patch output')
    return bytes(data)


def c_digest(value):
    return '{'+','.join(f'0x{x:02x}' for x in value)+'}'


def generate(inputs, dest):
    if dest.exists() or dest.is_symlink():
        raise ValueError('Choose a new patch output directory.')
    manifest = games.expected_hashes()
    files = {}
    lines = []
    for year, path in zip((97,69,61),inputs,strict=True):
        stem = games.launch.NAMES[year]
        source = path.read_bytes()
        before = sha256(source).digest()
        if games.STOCK.get(before.hex()) != year:
            raise ValueError(f'Expected the original Windows {stem} executable, got {path}')
        # Compute the exact game in memory, so the build kit needs no game binaries.
        target = games.game(year,source)
        after = sha256(target).digest()
        if manifest[stem+'.EXE'] != after.hex():
            raise ValueError(f'Release manifest mismatch for {stem}.EXE')
        if len(source)%64 or len(target)%64 or max(len(source),len(target))>=0x20000000:
            raise ValueError('Unsupported PE size for the Win32 integrity check')
        patch = encode(source,target)
        if decode(source,patch,len(target)) != target:
            raise ValueError(f'Patch verification failed for {stem}.EXE')
        files[f'{year}.bin'] = patch
        lines.append(f'{{{len(source)}, {len(target)}, {len(patch)}, "{stem}", delta{year}, '
                     f'{c_digest(before)}, {c_digest(after)}}},\n')
    files['meta.h'] = ''.join(lines).encode('ascii')

    dest.mkdir(parents=True)
    created = []
    try:
        for name, content in files.items():
            path = dest/name
            with path.open('xb') as f:
                created.append(path)
                f.write(content)
            if path.read_bytes() != content:
                raise OSError(f'Failed to verify {path}')
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        dest.rmdir()
        raise
    for name, stream in files.items():
        print(name, len(stream), 'bytes')


if __name__ == '__main__':
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    try:
        generate([Path(x) for x in sys.argv[1:4]],Path(sys.argv[4]))
    except (ValueError,OSError) as exc:
        sys.exit(str(exc))
