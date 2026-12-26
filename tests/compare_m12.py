"""Optional M12 to M18 audit. Pass the gtawin directory from the M12 package."""
from pathlib import Path
from hashlib import sha256
import sys
from pe import PE,u32

ROOT=Path(__file__).resolve().parents[1]
games=[
 ('GTA','GTAWFX','GTA3DFX.DLL','6ab32e436842b8e0fc7924f6e52c56532cfe167478ac6e1df1653e0fc4b04768'),
 ('GTAL69','GTA69FX','GT69DFX.DLL','f284a7ea5d0c9854e0a0ff132bc1011241f121059ff28b9632d7b1367b46b69d'),
 ('GTAL61','GTA61FX','GT61DFX.DLL','10a5d75dfbb7aafce15bfef45002f9b6cb05fbe2bc03c54d7ed6c7142e223f36')]
sys.path.insert(0,str(ROOT/'src/d3d'))
from compact import RASTER,INPUTS
def verify(ref):
    for y,(name,old,lib,digest) in zip((97,69,61),games):
        prev=PE(ref/(old+'.EXE'))
        assert sha256(prev.data).hexdigest()==digest
        exe=PE(ROOT/'gtawin'/(name+'.EXE'))
        assert prev.opt==exe.opt and prev.base==exe.base
        assert prev.dirs[2]==exe.dirs[2] and exe.dirs[5][0]==prev.dirs[5][0]
        assert exe.dirs[5][1]>prev.dirs[5][1]
        assert exe.sec['.vstate'][2]==0
        shift=INPUTS[y][2]-exe.base
        rw=prev.sec['.fxdata'][0]
        rx,n,count,offset,flags=prev.sec['.fxcode']
        assert prev.dirs[1]==(rw,220) and exe.dirs[1]==(rw,180)
        assert exe.sec['.fxcode'][0]==rx and u32(exe.data,exe.opt+16)==rx+count
        assert u32(exe.buf,rw+0x604)==u32(prev.data,prev.opt+16)
        assert {k:v for k,v in prev.imports.items() if k not in (lib,'GLIDE2X.DLL')}==exe.imports
        assert len(prev.imports['GLIDE2X.DLL'])==24
        for sym,slot in prev.imports[lib]:
            assert exe.string(u32(exe.buf,slot)+2)==sym
        assert b'MGL Fatal Error!' not in exe.data
        for delta in (0,0x1000000):
            a,b=prev.relocated(delta),exe.relocated(delta)
            # Two immediate operands expand the original five-row
            # Options wraparound to include the Renderer and VSync rows.
            for site in {97:(0x8c21,0x8c44),69:(0x392dd,0x392f8),61:(0x395ad,0x395c8)}[y]:
                assert a[site]==5 and b[site]==7
                a[site]=7
            if y==97:
                # M12 inherited a modified GTA input. M18 restores retail
                # code and uses the existing menu flag for the CD check.
                for site,old,new in ((0x58a79,'b001','32c0'),(0x58a83,'90b001','0f95c0'),
                                     (0x92686,'b001','32c0'),(0xbfae0,'01','00')):
                    stop=site+len(bytes.fromhex(old))
                    assert a[site:stop]==bytes.fromhex(old) and b[site:stop]==bytes.fromhex(new)
                    a[site:stop]=bytes.fromhex(new)
            for lo,hi in RASTER:
                a[lo+shift:hi+shift]=b[lo+shift:hi+shift]
            # Retaining the last raster loop also restores adjacent linker
            # padding in the London files up to the next 512-byte boundary.
            if y!=97:
                t=RASTER[-1][1]+shift
                stop=(t+511)&~511
                assert not any(a[t:stop]) and b[t:stop]==b'\xcc'*(stop-t)
                a[t:stop]=b[t:stop]
            end=exe.dirs[5][0]
            assert a[:end]==b[:end]
            assert a[rx:rx+count]==b[rx:rx+count] and a[rw:rw+160]==b[rw:rw+160]
        print(name, 'matches expected M12 section differences, all native imports and',len(prev.imports[lib]),'hook slots')
if __name__=='__main__':verify(Path(sys.argv[1]))
