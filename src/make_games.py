"""Build one to three multi-renderer games from the supported Windows EXEs.

Usage: python3 -B src/make_games.py ORIGINAL.EXE [OTHER.EXE ...] NEW_FOLDER

Run on a modern PC or Mac with Python 3.10+. The last argument is the
new folder for the game executables. No compiler or game installation needed
on this computer. No installed files are written.
"""
from hashlib import sha256
from pathlib import Path
import sys
import launch
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parent/"d3d"))
import build
import compact

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(build.BASE))
import patch

STOCK = {digest: year for year, digest in {97:patch.WIN_SHA, **build.HASH}.items()}
def expected_hashes():
    return {line.split()[1]:line.split()[0] for line in (ROOT/'RUNTIME.SHA').read_text().splitlines()}

def game(year,raw,objdir=None):
    intermediate = patch.patch(raw) if year == 97 else build.patch(year, raw)
    parts=['GD3D'+str(year)]
    if objdir is not None:
        objects=[(objdir/(name+'.DLL')).read_bytes() for name in parts]
    else:
        with ZipFile(ROOT/'src/renderers.zip') as z:
            objects=[z.read(name+'.pe') for name in parts]
    return launch.bind(year,compact.compact(year,intermediate),objects)

def make(files, dest):
    if dest.exists() or dest.is_symlink():
        raise ValueError('Choose a new output directory.')
    EXPECTED=expected_hashes()
    pairs = {}
    for path in files:
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        if digest not in STOCK:
            raise ValueError(f'Unsupported Windows EXE {path} (SHA-256 {digest}). Use an unmodified retail release.')
        year = STOCK[digest]
        exe = launch.NAMES[year]+'.EXE'
        if exe in pairs:
            raise ValueError(f'Duplicate input for {exe}.')
        pairs[exe] = game(year,raw)
    for name, data in pairs.items():
        if sha256(data).hexdigest() != EXPECTED[name]:
            raise ValueError(f'Unexpected build or damaged package for {name}.')
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Create exclusively so even a pre-existing empty folder is never reused.
    dest.mkdir()
    for name, data in pairs.items():
        with (dest/name).open('xb') as f:
            f.write(data)
        if sha256((dest/name).read_bytes()).hexdigest() != EXPECTED[name]:
            raise OSError(f'Output verification failed for {name}.')
        print('Verified', name, EXPECTED[name])
    print(f'Copy the {len(pairs)} files from {dest} into GTAWIN.')

if __name__ == '__main__':
    if not __debug__ or not 3 <= len(sys.argv) <= 5:
        raise SystemExit(__doc__)
    try:
        make([Path(x) for x in sys.argv[1:-1]], Path(sys.argv[-1]))
    except (ValueError, OSError) as error:
        sys.exit(str(error))
