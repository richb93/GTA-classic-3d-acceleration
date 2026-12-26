"""DirectDraw Original, x86 submitted primitive benchmark.
Run: python3 -B tests/d3d/bench_scene.py /path/to/extracted-M13
Requires both full releases, Python, Unicorn 2.1.4 and Capstone 5.

Same synthetic inputs through each release's actual EXE hooks at 640x480.
Only the guest path from each rendering thunk to its return is counted.
Block counts weight each dynamically visited block by decoded instructions.
REP instructions count as executed by Unicorn. No timing, PCI, Windows or
hardware cost is inferred. The synthetic scene generator, frame clear, HUD,
present and Windows/driver stubs are excluded. Results are NOT FPS.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve()
CURRENT=HERE.parents[2]

def measure(root,year):
    os.environ['DX_TEST_ROOT']=str(root)
    sys.path.insert(0,str(root/'tests/d3d'))
    from verify_dx import Driver, start, setup_world, shutdown, TILES, PAL, SCENE, DATA, LFB, words
    from capstone import Cs,CS_ARCH_X86,CS_MODE_32
    from unicorn import UC_HOOK_BLOCK
    import hashlib
    cs=Cs(CS_ARCH_X86,CS_MODE_32)
    results=[]
    for label in ('reused','churn','mixed'):
        r=Driver(year,renderer='DirectDraw')
        if root==CURRENT:r.settings['LogFile']='1'
        start(r)
        setup_world(r)
        assert r.settings['FrameRate']=='Original'
        # Four contiguous indexed pages and a separate sprite sheet. Each
        # tile has a 2x2 motif, with a guaranteed solid area in each quadrant.
        atlas=DATA+0x90000
        page=bytearray(4*65536)
        palette=(0,0xf800,0x07e0,0x001f,0xffff,0x07ff,0xffe0,0xf81f)
        for i,color in enumerate(palette):r.put(PAL+256*i,color)
        def ink(idx,x,y):return 1+(idx+(x>=32)+2*(y>=32))%7
        for idx in range(64):
            p=(idx//16)*65536+((idx//4)&3)*16384+(idx&3)*64
            for y in range(64):
                page[p+256*y:p+256*y+64]=b''.join(bytes([ink(idx,x,y)])*32 for x in (0,32))
        r.u.mem_write(atlas,bytes(page))
        r.invoke(0x4a7efb+{97:0,69:0xddb0,61:0xead0}[year],atlas,0,0,0,cdecl=True)
        for y in range(16):
            r.u.mem_write(TILES+256*y,(bytes(16) if y<2 or y>=14 else bytes(2)+bytes([7])*12+bytes(2)))
        r.call('FxMode',7,index=1)
        code=bytearray()
        def emit(name,*args):
            site=r.calls[name][1][0]
            thunk=(site+5+r.get(site+1))&0xffffffff
            assert r.u.mem_read(site,1)==b'\xe8'
            for x in reversed(args):code.extend(b'\x68'+words(x))
            code.extend(b'\xb8'+words(thunk)+b'\xff\xd0\x83\xc4'+bytes([4*len(args)]))
        # Identical geometric workload in the two cache cases. M13 has
        # exactly 44 entries for this 64x64 source texture size.
        probes=[]
        actors=[]
        if label in ('reused','churn'):
            for i in range(45):
                x=20+(i%9)*40;y=20+(i//9)*40
                idx=i%(8 if label=='reused' else 45)
                emit('FxTopH',0,idx,x,x+32,x,x+32,y,y+32)
                probes.append((x+6,y+6,palette[ink(idx,12,12)]))
            primitives=45
        else:
            # A ground layer, pitched facades and roofs, then masked sprites.
            # 24 ground textures + 8 wall/roof textures fit in the old cache.
            for i in range(120):
                x=8+52*(i%12);y=10+46*(i//12)
                idx=i%24
                emit('FxTopH',0,idx,x,x+52,x,x+52,y,y+46)
                probes.append((x+4,y+4,palette[ink(idx,4,4)]))
                if i%4==2:
                    emit('FxH',0,24+i%8,x+10,x+40,x+7,x+43,y+23,y+40)
                    emit('FxTopH',0,24+(i//4)%8,x+10,x+40,x+10,x+40,y+7,y+23)
                if i%5==0:actors.append((x+15,y+15))
            for x,y in actors:
                emit('FxSprite',TILES,x+16,x,x,x+16,y,y,y+16,y+16,16,16)
                probes.append((x+8,y+8,0xf81f))
            primitives=120+60+len(actors)
        assert SCENE+len(code)+1<atlas
        r.u.mem_write(SCENE,bytes(code)+b'\xc3')
        # Hook blocks only once all setup has finished. Flush any prior
        # translations before sampling. Measure only actual draw functions.
        active=False
        total=fp=draws=0
        sizes={}
        def tick(uc,pc,size,ctx):
            nonlocal active,total,fp,draws
            if SCENE<=pc<=SCENE+len(code):
                active=True
                return
            if not active:return
            # Retire the active interval at the return from the injected
            # scene to the game's world wrapper, before the HUD or flip.
            if pc in stops:
                active=False
                return
            if not (0x400000<=pc<0x1000000 or 0x10000000<=pc<0x11000000):
                raise AssertionError(('Unexpected call during draw',hex(pc)))
            if pc in thunks:draws+=1
            key=(pc,size)
            if key not in sizes:
                ops=tuple(cs.disasm_lite(bytes(uc.mem_read(pc,size)),pc))
                assert sum(op[1] for op in ops)==size,(hex(pc),size)
                sizes[key]=(len(ops),sum(op[2].startswith('f') for op in ops))
            n,f=sizes[key]
            total+=n
            fp+=f
        thunks=set()
        for k in ('FxH','FxTopH','FxSprite'):
            site=r.calls[k][1][0]
            thunks.add((site+5+r.get(site+1))&0xffffffff)
        # The harness routes both the full-frame and direct-world paths
        # through SCENE. Terminate on the final token, using a separate
        # straight-line block independent of either release's callers.
        end=SCENE+len(code)+5
        r.u.mem_write(SCENE+len(code),b'\xe9'+bytes(4)+b'\xc3')
        stops={end}
        r.u.hook_add(UC_HOOK_BLOCK,tick)
        r.u.ctl_flush_tb()
        digests=[]
        for passname in ('cold','repeat'):
            total=fp=draws=0
            r.clock+=200000
            r.call('FxDraw')
            assert not active and draws==primitives,(label,draws,primitives)
            r.call('FxPresent')
            assert r.w==640 and r.h==480
            for x,y,color in probes:
                got=r.get(LFB+y*r.pitch+2*x)&65535
                assert got==color,(label,x,y,hex(got),hex(color))
            digest=hashlib.sha256(b''.join(r.u.mem_read(LFB+y*r.pitch,1280) for y in range(480))).hexdigest()
            digests.append(digest)
            results.append((label,passname,draws,total,fp,len(probes),digest))
        assert digests[0]==digests[1]
        if root==CURRENT:assert b'Original Windows software rasteriser.' in r.log
        shutdown(r)
    return results

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path,help='Root of M13 full package')
    parser.add_argument('--year',type=int,choices=(97,69,61),default=97)
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not __debug__:sys.exit('Enable Python assertions.')
    if args.worker:
        print(json.dumps(measure(args.baseline.resolve(),args.year)))
        return
    def run(root):
        proc=subprocess.run([sys.executable,'-B',str(HERE),str(root.resolve()),'--year',str(args.year),'--worker'],
                            check=True,stdout=subprocess.PIPE,text=True)
        return json.loads(proc.stdout)
    if not (args.baseline/'gtawin/GDDW97.DLL').exists():sys.exit('Expected the extracted M13 full release.')
    prev,new=run(args.baseline),run(CURRENT)
    assert len(prev)==len(new)==6
    print('Original DirectDraw, game',args.year,'guest instructions, scene only')
    print('Case             Draws      M13         M17     Change       x87 M13 / M17   Probes')
    for a,b in zip(prev,new):
        assert a[:3]==b[:3] and a[5]==b[5]
        name=a[0]+' '+a[1]
        print(f'{name:<17} {a[2]:4} {a[3]:11,} {b[3]:11,} {100*(b[3]/a[3]-1):+8.1f}% {a[4]:11,} / {b[4]:4,}  {a[5]:4}')
    print('Interior colours verified. Native coverage and texture mapping may differ at edges.')
    print('Counts exclude display and simulation. No CPU-cycle or FPS prediction.')
if __name__=='__main__':main()
