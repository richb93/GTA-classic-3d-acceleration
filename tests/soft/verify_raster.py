"""Cross-compile raster.c and compare its guest pixel output to an independent
projective barycentric reference. Requires Unicorn and i686 LLVM-MinGW."""
import math
import os
from pathlib import Path
from random import Random
from struct import pack, unpack, unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn.x86_const import UC_X86_REG_ESP as SP, UC_X86_REG_EIP as IP, UC_X86_REG_EAX as AX

HERE = Path(__file__).resolve().parent
def guest(backend=None):
    with TemporaryDirectory() as folder:
        dll = Path(folder)/'raster.dll'
        source=HERE/'raster.c'
        if backend:
            source=Path(folder)/'bench.c'
            snippet=(HERE/'raster.c').read_text().replace('#include "../../src/ddraw/softdraw.inc"',backend.read_text())
            source.write_text(snippet+'\nEXPORT void raw_draw(Vertex *v,int quad){dx_emit(v,quad);}\n')
        subprocess.run([os.environ.get('CC','i686-w64-mingw32-clang'),
            '-std=c11','-O2','-Wall','-Wextra','-Werror','-march=i486','-mno-sse','-mfpmath=387',
            '-mstackrealign','-fno-stack-protector','-fno-builtin','-fno-asynchronous-unwind-tables',
            '-ffreestanding','-fdata-sections','-nostdlib','-shared',
            '-Wl,--entry,_init,--image-base,0x10000000','-o',str(dll),str(source)], check=True)
        image = dll.read_bytes()
    u = Uc(UC_ARCH_X86, UC_MODE_32)
    def read(a): return unpack('<I',u.mem_read(a,4))[0]
    def text(a): return bytes(u.mem_read(a,32)).split(b'\0')[0].decode()
    pe, = unpack_from('<I',image,60)
    opt = pe+24
    base, = unpack_from('<I',image,opt+28)
    size,headers = unpack_from('<II',image,opt+56)
    u.mem_map(base,size)
    u.mem_write(base,image[:headers])
    for i in range(unpack_from('<H',image,pe+6)[0]):
        rva,n,off = unpack_from('<III',image,opt+224+40*i+12)
        if n: u.mem_write(base+rva,image[off:off+n])
    d = base+read(base+opt+96)
    exports = {}
    for i in range(read(d+24)):
        name = text(base+read(base+read(d+32)+4*i))
        exports[name] = base+read(base+read(d+28)+4*(read(base+read(d+36)+2*i)&65535))
    stop,stack = 0x1000000,0x10ff000
    u.mem_map(stop,0x100000)
    def call(fn,*args):
        u.mem_write(stack,pack('<%dI'%(1+len(args)),stop,*args))
        u.reg_write(SP,stack)
        u.emu_start(exports[fn],stop,count=3000000)
        assert u.reg_read(SP)==stack+4 and u.reg_read(IP)==stop
        return u.reg_read(AX)
    return u,call

def orient(a,b,x,y):
    return (b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0])

def sample(verts,x,y):
    for tri in ([verts[:3],verts[2:]+verts[:1]] if len(verts)==4 else [verts]):
        a,b,c = tri
        d = orient(a,b,*c[:2])
        if d==0: continue
        if d<0: b,c = c,b
        edges = [(b,c),(c,a),(a,b)]
        p = [orient(i,j,x,y) for i,j in edges]
        if any(v<0 or (v==0 and (i[1]<j[1] or (i[1]==j[1] and i[0]>j[0])))
               for v,(i,j) in zip(p,edges)): continue
        s,t,q = (sum(k*v[index] for k,v in zip(p,(a,b,c))) for index in (2,3,4))
        yield s/q,t/q

def point(x,y,s,t,q):
    return unpack('<5f',pack('<5f',x,y,s*q,t*q,q))

def cases(r):
    for q in (1.0,1/64):
        for s0,s1,t0,t1 in [(0,255,0,255),(0.5,-254.5,254.5,0.5),(-250.5,198.25,-123,244)]:
            yield [point(x,y,s,t,q) for x,y,s,t in [(30,1,s0,t0),(-3,1,s1,t0),
                                                      (-3,29,s1,t1),(30,29,s0,t1)]]
    for _ in range(15):
        for vertical in (True,False):
            a,b,c,d = [r.randrange(-20,50) for _ in range(4)]
            yield [point(y,x,s,t,q) if vertical else point(x,y,s,t,q)
                   for x,y,s,t,q in ((a,0,.5,.5,1/64),(b,0,.5,254.5,1/64),
                                      (c,23,-254.5,254.5,1/128),(d,23,-254.5,.5,1/128))]
        for precision in (1,16):
            for flat in (True,False):
                yield [point(r.randrange(-10*precision,50*precision)/precision,
                             r.randrange(-10*precision,40*precision)/precision,
                             r.uniform(-255,255),r.uniform(-255,255),
                             1 if flat else 1/r.randrange(64,512)) for _ in range(3)]
    yield [point(x,y,s,t,1) for x,y,s,t in ((-32768,-32768,0,0),(32767,-32768,254,0),
                                           (32767,32767,254,254),(-32768,32767,0,254))]
    yield [point(x,y,0,0,1) for x,y in ((0,0),(1,1),(2,2))]
    yield [point(x,y,0,0,1) for x,y in ((-1,0),(0,1),(-1,23))]

def half_pixel_walls(r):
    for _ in range(500):
        a,b,c,d,e,f = [r.randrange(-10,50)+.5 for _ in range(6)]
        yield [point(y,x,s,t,q) for x,y,s,t,q in ((a,e,.5,.5,1/64),(b,e,.5,254.5,1/64),
                                                 (c,f,-254.5,254.5,1/128),(d,f,-254.5,.5,1/128))]

def rectangles(r):
    # Both vertex windings. U or V can run down a screen column,
    # with either sign. The fractional case also models a replay frame.
    for x,y,w,h,q in [(0,0,64,64,1/64), (1,2,24,21,1), (-5,0,13,17,1/128),
                      (3.625,2.25,12.625,14.375,1/128), (-18,-12,38,43,1/256),
                      (9,3,1,20,1), (0,23,32,1,1), (0,0,32,24,1/64)]:
        for transpose in (False,True):
            for rotation in range(4):
                corners=[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
                uv=[(.5,.5),(254.5,.5),(254.5,254.5),(.5,254.5)]
                yield [point(*corners[k],*uv[(k+rotation)%4],q)
                       for k in ([0,3,2,1] if transpose else [0,1,2,3])]
                yield [point(*corners[k],*uv[(rotation-k)%4],q)
                       for k in ([0,3,2,1] if transpose else [0,1,2,3])]

def check(generate):
    u,call = guest()
    w,h = 32,24
    image,texture,vertex = 0x2001000,0x2003000,0x200c000
    u.mem_map(0x2000000,0x10000)
    assert call('init',image,w,h)==1
    poison = b'\xab\xcd'*64
    empty = b'\x34\x12'*(w*h)
    r = Random(1997)
    total = edges = 0
    for pool in range(5):
        n=8<<pool
        for masked in (False,True,False): # replace the same slot, changing alpha coverage
            argb=[(0 if masked and k%17==0 else 0x8000)|k for k in range(n*n)]
            argb[-4:]=[0x8000,0xfc00,0x83e0,0x801f]
            u.mem_write(texture,pack('<%dH'%len(argb),*argb))
            assert call('bind',pool,texture)==n
            def rgb(x,y):
                c=argb[(y%n)*n+x%n]
                if c<0x8000:return 0x1234
                return ((c&0x7fe0)<<1)|((c>>4)&32)|(c&31)
            for i,verts in enumerate(generate(r)):
                if generate!=rectangles and not masked and i>7:break
                u.mem_write(image-len(poison),poison+empty+poison)
                u.mem_write(vertex,b''.join(pack('<15f',x,y,*([0]*7),s,t,q,0,0,0) for x,y,s,t,q in verts))
                cw=(0x37f,0x77f,0xb7f,0xf7f)[i%4]
                assert call('draw',vertex,len(verts)-3,cw)==cw
                assert u.mem_read(image-len(poison),len(poison))==poison
                assert u.mem_read(image+len(empty),len(poison))==poison
                out=unpack('<%dH'%(w*h),u.mem_read(image,len(empty)))
                for k,c in enumerate(out):
                    x,y=k%w,k//w
                    valid={0x1234}
                    for s,t in sample(verts,x+.5,y+.5):
                        s*=n/256;t*=n/256
                        eps=.0001
                        choices={rgb(math.floor(s+l),math.floor(t+m)) for l in (-eps,eps) for m in (-eps,eps)}
                        if len(choices)>1: edges+=1
                        valid=(valid if 0x1234 in choices else set()) | (choices-{0x1234})
                    assert c in valid,(pool,i,x,y,hex(c),list(map(hex,valid)),verts)
                total+=1
    assert call('done')==1
    print(f'{total} guest draws, {total*w*h} pixels checked. Guard bytes and x87 mode unchanged.')
    print(f'{edges} samples within 0.0001 texel of a boundary accepted either neighbouring texel.')

if __name__=='__main__':
    check(cases)
    if '--walls' in sys.argv:check(half_pixel_walls)
    if '--rectangles' in sys.argv:check(rectangles)
