"""Supply GTA, London 69, London 61, then optional kit root and unsupported GTA input."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess,sys
from itertools import combinations
ROOT=Path(__file__).resolve().parents[1]
def main(gta,uk,addon,kit=ROOT,unsupported=None):
    sources=[Path(p).resolve() for p in (gta,uk,addon)]
    originals=[p.read_bytes() for p in sources]
    kit=Path(kit).resolve()
    names=['GTA.EXE','GTAL69.EXE','GTAL61.EXE']
    def run(dest,args,ok=True):
        rs=subprocess.run([sys.executable,'-B',str(kit/'src/make_games.py'),*args,str(dest)],
                          capture_output=True,text=True,cwd=dest.parent)
        assert (rs.returncode==0)==ok and 'Traceback' not in rs.stderr,(rs.stdout,rs.stderr)
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        for count in range(1,4):
            for keys in combinations(range(3),count):
                dest=base/('set '+'-'.join(map(str,keys)))
                run(dest,[sources[k] for k in reversed(keys)])
                files={names[k] for k in keys}
                assert files=={p.name for p in dest.iterdir()}
                for name in files:
                    assert (dest/name).read_bytes()==(ROOT/'gtawin'/name).read_bytes()
        wrong=base/'wrong.exe'
        wrong.write_bytes(originals[0][:-1])
        for args in [[wrong],[sources[1],wrong],[sources[0]]*2,[ROOT/'gtawin/GTA.EXE']]:
            dest=base/'should not exist'
            run(dest,args,False)
            assert not dest.exists()
        run(base,sources,False)
        assert not (base/'GTA.EXE').exists()
        # A same-size unknown file must fail even if the disc code matches.
        bad=bytearray(originals[0])
        bad[0x1000]^=1
        wrong.write_bytes(bad)
        run(dest,[wrong],False)
        assert not dest.exists()
        if unsupported:
            other=Path(unsupported).resolve()
            before=other.read_bytes()
            assert before!=originals[0]
            run(dest,[other],False)
            assert not dest.exists()
            run(dest,[sources[1],other],False)
            assert not dest.exists()
            assert other.read_bytes()==before
    assert [p.read_bytes() for p in sources]==originals
    print('Verified all seven game subsets and',6+2*int(bool(unsupported)),'refusal cases. Inputs unchanged.')
if __name__=='__main__':main(*sys.argv[1:])
