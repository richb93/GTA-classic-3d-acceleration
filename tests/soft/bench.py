"""Compare isolated i486 software draws to the previous full source package.
Usage: CC=i686-w64-mingw32-clang python3 -B tests/soft/bench.py path/to/M13
Requires Unicorn 2.1.4, Capstone 5 and LLVM-MinGW. Draw and return instructions
only. Excludes input preparation, resource uploads, game logic and presentation.
"""
import sys
from collections import Counter
from pathlib import Path
from struct import pack
from capstone import Cs, CS_ARCH_X86, CS_MODE_32
from unicorn import UC_HOOK_BLOCK
from unicorn.x86_const import UC_X86_REG_FPCW
from verify_raster import guest, point, HERE

def probe(root):
    u,call=guest(root/'src/ddraw/softdraw.inc')
    u.mem_map(0x2000000,0x30000)
    width=height=160
    screen,texture,vertices=0x2002000,0x2010000,0x2020000
    assert call('init',screen,width,height)
    dis=Cs(CS_ARCH_X86, CS_MODE_32)
    costs={}
    visits=Counter()
    def block(uc,pc,size,unused):
        key=pc,size
        if key not in costs:
            ops=[i[2] for i in dis.disasm_lite(uc.mem_read(pc,size),pc)]
            costs[key]=len(ops),sum(x.startswith('f') for x in ops),sum(x.startswith('fdiv') for x in ops)
        visits[key]+=1
    u.hook_add(UC_HOOK_BLOCK,block)
    def measure(verts,masked):
        image=b'\xec\xb8'*(width*height)
        u.mem_write(screen,image)
        u.mem_write(texture,pack('<4096H',*[(0 if masked and i%17<4 else 0x8000)|i for i in range(4096)]))
        assert call('bind',3,texture)==64
        u.mem_write(vertices,b''.join(pack('<15f',x,y,*([0]*7),s,t,q,0,0,0) for x,y,s,t,q in verts))
        u.reg_write(UC_X86_REG_FPCW,0x37f)
        visits.clear()
        call('raw_draw',vertices,len(verts)-3)
        assert u.reg_read(UC_X86_REG_FPCW)==0x37f
        counts=tuple(sum(costs[k][i]*v for k,v in visits.items()) for i in range(3))
        return counts,bytes(u.mem_read(screen,len(image)))
    return measure

def cases():
    for w in (32,47,64,87):
        xy=[(8,11),(8+w,11),(8+w,11+w),(8,11+w)]
        uv=[(.5,.5),(254.5,.5),(254.5,254.5),(.5,254.5)]
        for name,steps in [('tile',0),('rotated tile',1),('mirror tile',2)]:
            yield name,[point(x,y,*uv[(i+steps)%4],1/128) for i,(x,y) in enumerate(xy)],False
        yield 'masked tile',[point(x,y,*uv[i],1) for i,(x,y) in enumerate(xy)],True
        yield 'rotated sprite',[point(x,y,*uv[i],1) for i,(x,y) in enumerate([(14,0),(14+w,14),(w,w+14),(0,w)])],True
        for vertical in (False,True):
            coords=((4,15,.5,.5,1/64),(8+w,15,254.5,.5,1/64),(17+w,49,254.5,254.5,1/128),(19,49,.5,254.5,1/128))
            yield 'vertical wall' if vertical else 'horizontal wall',[point(y,x,t,s,q) if vertical else point(x,y,s,t,q) for x,y,s,t,q in coords],False

if __name__=='__main__':
    base,updated=probe(Path(sys.argv[1])),probe(HERE.parents[1])
    stats={}
    for name,v,mask in cases():
        b,old=base(v,mask)
        a,new=updated(v,mask)
        assert old==new,(name,v,sum(i!=j for i,j in zip(old,new)))
        bucket=stats.setdefault(name,[0]*6)
        for k,n in enumerate(b+a):bucket[k]+=n
    print('Four draws per row. M13 / current instructions, x87, FDIV, identical pixels')
    stats['Total']=[sum(x) for x in zip(*stats.values())]
    for name,(b,f,d,a,g,e) in stats.items():
        print(f'{name:<17} {b:8}/{a:8} ({100*a/b-100:+.1f}%)  x87 {f:6}/{g:6}  div {d:4}/{e:4}')
