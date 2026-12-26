"""Usage: CC=i686-w64-mingw32-clang python3 -B src/rebuild.py GTAWIN.EXE GTA_UK.EXE GTA_61.EXE NEW_FOLDER"""
import sys,os,re,subprocess,tempfile,shutil
from hashlib import sha256
from pathlib import Path
from make_games import game,build,launch,STOCK,ROOT,expected_hashes
SRC=ROOT/'src'

def unified(year,out):
    filename='GD3D'+str(year)+'.DLL'
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/'src'
        if year==97:shutil.copytree(build.BASE,src)
        else:
            src.mkdir()
            build.translate(year,src)
        shutil.copyfile(SRC/'settings.inc',src/'settings.inc')
        script=(build.BASE/'build.sh').read_text().replace('GD3D97.DLL',filename)
        for helper in [SRC/'glide/base/glide.inc',SRC/'glide/base/glide16.inc',*sorted((SRC/'ddraw').glob('*.inc'))]:
            shutil.copyfile(helper,src/helper.name)
        (src/'build.sh').write_text(script)
        subprocess.run(['sh',str(src/'build.sh')],check=True)
        shutil.copyfile(src.parent/'gtawin'/filename,out/filename)

def rebuild(inputs,dest):
    if dest.exists() or dest.is_symlink():sys.exit('Use a new directory for the build')
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)
        obj=folder/'select.o'
        subprocess.run([os.environ.get('CC','i686-w64-mingw32-clang'),'-c','-march=i486',str(SRC/'select.s'),'-o',str(obj)],check=True)
        if launch.code_from_coff(obj.read_bytes())!=launch.CODE:sys.exit('Selector differs from the embedded code')
        out=folder/'gtawin'
        out.mkdir()
        objdir=folder/'objects'
        objdir.mkdir()
        for year,f in zip((97,69,61),inputs):
            raw=Path(f).read_bytes()
            if STOCK.get(sha256(raw).hexdigest())!=year:sys.exit('Unexpected input or order: '+str(f))
            unified(year,objdir)
            (out/(launch.NAMES[year]+'.EXE')).write_bytes(game(year,raw,objdir))
        files={p.name:sha256(p.read_bytes()).hexdigest() for p in out.iterdir()}
        assert len(files)==3
        expected=expected_hashes()
        for name,value in sorted(files.items()):print(name,'identical' if expected.get(name)==value else 'changed',value)
        shutil.copytree(out,dest)
        if files!=expected:sys.exit('Build differs from release. Check toolchain and sources.')

if __name__=='__main__':
    if len(sys.argv)!=5 or not __debug__:sys.exit(__doc__)
    rebuild(sys.argv[1:-1],Path(sys.argv[-1]))
