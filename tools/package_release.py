"""Create the two distribution archives from a checkout and a verified GTAPATCH.EXE."""
import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
PY_FILES = (
    'src/make_games.py', 'src/launch.py', 'src/embed.py', 'src/renderers.zip',
    'src/d3d/build.py', 'src/d3d/compact.py', 'src/d3d/audio.py', 'src/d3d/menu.py',
    'src/d3d/video.py', 'src/d3d/world.py', 'src/d3d/base/patch.py',
    'src/d3d/base/music_patch.py', 'src/d3d/base/music_menu.py',
)


def dos(path):
    return (ROOT / path).read_text(encoding='ascii').replace('\n', '\r\n').encode('ascii')


def checksums(files, newline="\r\n"):
    return ''.join(f'{sha256(v).hexdigest()}  {k}{newline}'
                   for k, v in sorted(files.items())).encode('ascii')


def archive(path, files):
    files['FILES.SHA'] = checksums(files)
    with ZipFile(path, 'x') as z:
        for name, data in sorted(files.items()):
            item = ZipInfo(name, date_time=(2026, 12, 26, 0, 0, 0))
            item.create_system = 0
            item.external_attr = 0x20
            z.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(path) as z:
        if z.testzip() or sorted(z.namelist()) != sorted(files) or any(
                z.read(k) != v for k, v in files.items()):
            raise ValueError(f'Archive verification failed for {path.name}')
    print(path.name, path.stat().st_size, 'bytes')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('patcher', type=Path, help='Verified native M19 Windows patcher')
    parser.add_argument('output', type=Path, help='New directory')
    args = parser.parse_args()
    exe = args.patcher.read_bytes()
    if sha256(exe).hexdigest() != 'b9c64915a95a0a1b63d36802f0637e0c3cb3bf7e87eabf30371b0cf7ffeea8a0':
        parser.error('Expected the verified M19 GTAPATCH.EXE.')
    python = {name: (ROOT / name).read_bytes() for name in PY_FILES}
    python['RUNTIME.SHA'] = dos('RUNTIME.SHA')
    python['README.TXT'] = dos('tools/python-patcher.txt')
    native = {'GTAPATCH.EXE': exe, 'README.TXT': dos('PATCH.TXT')}
    native['GAME.TXT'] = python['GAME.TXT'] = dos('GAME.TXT')
    args.output.mkdir()
    native_path = args.output / 'GTAPATCH.ZIP'
    python_path = args.output / 'GTA-Python-M19.zip'
    archive(native_path, native)
    archive(python_path, python)
    (args.output / 'SHA256SUMS.txt').write_bytes(checksums(
        {p.name: p.read_bytes() for p in [native_path, python_path]}, newline='\n'))


if __name__ == '__main__':
    main()
