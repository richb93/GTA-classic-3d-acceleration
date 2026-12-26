"""Run with Python 3 and Unicorn 2.1.4. Emulates the shipped Win32 EXEs'
hooks, native F8/F11 logic and embedded renderers. Windows and the DX6 hardware
interfaces are simulated. The CPU-written pixels and HAL inputs can be
checked offline. Actual Direct3D rasterisation still needs a real driver.
"""
import struct,sys
from unicorn import UC_HOOK_CODE
from dx_win32 import STACK,DATA,HWND,words,UC_X86_REG_EIP
from dx_com import Driver,RGB565,RGB555,ARGB1555,ARGB4444,SECONDARY,LFB,ENUM_DEPTH

TILES,PAL,SCENE=DATA+0x10000,DATA+0x20000,DATA+0x50000
MODE_ID={512:3,640:7,800:8,1024:12}

def col(r,p):
    return p if r.display==RGB565 else ((p>>1)&0x7fe0)|(p&31)

def boot(r):
    r.select()
    r.put(STACK+24,r.exe)
    r.call('FxInit',STACK+24)
    assert r.opened[-1]==(640,480)
    return r.active

def start(r):
    boot(r)
    assert r.active==r.settings.get('Renderer','DirectDraw'),r.attempts
    if r.secondary:assert r.count['DirectDrawEnumerateA']
    if r.secondary:assert r.adapter==SECONDARY
    if r.software:
        assert not r.states and not r.count['d3d.CreateDevice']
        return
    assert r.states[7]==0 and r.states[14]==0 and r.states[15]==1
    assert r.states[4]==1 and r.states[22]==1 and r.states[27]==0
    assert (r.states[24],r.states[25])==((129,7) if r.restricted else (128,5))
    assert r.states[0,16]==r.states[0,17]==(1 if r.restricted else 2)

def shutdown(r):
    r.call('FxShutdown')
    assert not r.live and not r.locks and not r.heap and not r.scene
    assert not r.gl_init and not r.gl_locked and not r.gl_owns and not r.exclusive
    assert not any(r.references.values()),r.references
    assert not r.get(ENUM_DEPTH)
    assert r.count['dev.BeginScene']==r.count['dev.EndScene']
    assert r.count['surf.Lock']-r.count['reject.writeonly']==r.count['surf.Unlock']
    assert r.count['DestroyWindow']==1
    assert not r.log_open
    if r.settings.get('LogFile')=='1' and r.log_writable:
        assert r.log_opens and r.count['WriteFile'] and r.log
        assert not any(x in r.log for x in (b'GUARD FAIL',b'Fatal:'))
    elif r.settings.get('LogFile')!='1':
        assert not r.log_opens and not r.count['WriteFile']

def focus(r):
    opened=len(r.opened)
    r.foreground=False
    r.invoke(r.wndproc,HWND,0x1c,0,7)
    assert r.live or r.gl_owns
    r.resume=True
    r.call('FxKey')
    assert r.foreground and not r.resume and r.visible
    assert len(r.opened)==opened+1 and r.opened[-1]==r.opened[-2]

def network(r):
    # DirectPlay2A object pointer, list head, count, original allocator/free.
    # Preserve the game's own session enumeration and callback routines.
    dplay,head,count,alloc,free={
        97:(0x657ca8,0x657c68,0x657c70,0x4ae2d0,0x4ae2e0),
        69:(0x84a190,0x84a150,0x84a158,0x4d1180,0x4d1670),
        61:(0x84bdb0,0x84bd70,0x84bd78,0x4d2140,0x4d2630),
    }[r.year]
    obj=DATA+0x70000
    table,title,desc,node,found,cancel,host=[obj+i*256 for i in range(1,8)]
    r.put(dplay,obj)
    r.put(obj,table)
    r.put(table+0x60,host)
    r.put(head,0)
    r.put(count,0)
    r.u.mem_write(title,b'Test LAN\0')
    r.put(desc,80)
    r.u.mem_write(desc+8,bytes(range(16)))
    r.put(desc+0x30,title)
    r.u.mem_write(alloc,b'\xb8'+words(node)+b'\xc3')
    r.u.mem_write(free,b'\xc3')
    # A mock service provider invokes EnumSessions' callback with a result,
    # returns "user cancelled" on the next call and accepts a host request.
    r.u.mem_write(found,b'\x6a\0'*3+b'\x68'+words(desc)+b'\xff\x54\x24\x20\x31\xc0\xc2\x18\0')
    r.u.mem_write(cancel,b'\xb8'+words(0x88770118)+b'\xc2\x18\0')
    r.u.mem_write(host,b'\x31\xc0\xc2\x0c\0')
    prompts=[]
    def verify_windows(u,pc,size,ctx):
        assert not r.live and not r.scene and not r.visible and not r.locks
        prompts.append(pc)
    for pc in (found,cancel,host):
        r.u.hook_add(UC_HOOK_CODE,verify_windows,begin=pc,end=pc)
    for pc in (found,cancel,host):
        before=r.flips
        r.put(LFB,0xdeadbeef)
        if pc==host:assert r.call('FxCreateSession',title)==1
        else:
            r.put(table+0x34,pc)
            assert r.call('FxFindSessions')==1
        if pc==found:
            assert r.get(count)==1 and r.get(head)==node and r.string(node+16)=='Test LAN'
        else:assert r.get(count)==0 and r.get(head)==0
        assert r.visible and r.w==640 and r.flips==before+1 and r.get(LFB)==0x10000
    assert prompts==[found,cancel,host]

def movie(r):
    base=r.heap.copy()
    assert r.call('FxMode',-2,index=2)
    desc=r.get(r.va(0x4bfc30))
    buf=r.get(desc+0x1a0)
    assert buf and r.heap[buf]==640*480
    r.put(DATA,0,320,200,2)
    r.u.mem_write(DATA+0x6c,b'\0\0\0\xff\xff\xff'+bytes(762))
    r.call('FxPalette',DATA+0x6c)
    src=buf+(20*640 if r.year==97 else 0)
    r.u.mem_write(src,b'\x01')
    r.u.mem_write(src+199*640+319,b'\x01')
    if r.year!=97:r.call('FxMovieRect',0,0,0,0,320,200,160,120,480,320)
    r.u.mem_write(LFB,b'\xad'*(r.pitch*480))
    assert r.call('FxMovieFrame')==0
    white=struct.pack('<H',col(r,65535))*2
    pad=b'\xad'*32
    black=bytes(1280)+pad
    frame=black*40+(white+bytes(1276)+pad)*2+black*396+(bytes(1276)+white+pad)*2+black*40
    assert r.u.mem_read(LFB,len(frame))==frame
    r.call('FxMovieClear')
    r.call('FxMovieEnd')
    assert r.heap==base

def menu(r):
    r.call('FxMode',-1,index=1)
    assert r.opened[-1]==(640,480)
    page=r.get(r.va(0x737034))
    assert page and r.get(r.va(0x5f3ac8))==page
    raw=struct.pack('<65536H',*range(65536))
    buf=(raw*5)[:640*480*2]
    r.u.mem_write(page,buf)
    r.u.mem_write(LFB,b'\xa5'*(r.pitch*480+4))
    before=r.flips
    r.call('FxMenu')
    assert r.flips==before+1
    if r.display==RGB555:
        raw=struct.pack('<65536H',*(col(r,x) for x in range(65536)))
        buf=(raw*5)[:640*480*2]
    expect=b''.join(buf[y*1280:y*1280+1280]+b'\xa5'*32 for y in range(480))
    assert r.u.mem_read(LFB,len(expect)+4)==expect+b'\xa5'*4

def setup_world(r):
    va=r.va
    for a in (0x657c4c,0x657c64,0x4c2dd0,0x655034,0x4c1a44,0x5f3a90):r.put(va(a),1)
    for a in (0x657c50,0x657c5c,0x6552b0,0x655074,0x5f3a8c,0x6794ac):r.put(va(a),0)
    r.put(va(0x782a00),TILES)
    # Initialise the original atlas, including its reciprocal table.
    if r.software:
        r.invoke(0x4a7efb+{97:0,69:0xddb0,61:0xead0}[r.year],TILES,0,0,0,cdecl=True)
    r.put(va(0x7829fc),PAL)
    r.put(PAL+256,0x07e0)
    r.put(PAL+512,0xf800)
    r.put(PAL+768,0x001f)
    r.put(PAL+1024,0xffff)
    r.u.mem_write(TILES,b'\1'*65536)
    r.u.mem_write(TILES+0x8000,b'\0'+b'\2'*15)
    for row in range(64):
        r.u.mem_write(TILES+128+row*256,b'\2'*64)
        halves=(2,1) if row<32 else (3,4)
        r.u.mem_write(TILES+192+row*256,b''.join(bytes([x])*32 for x in halves))
    # Replace the outer scene call with deterministic draws via the actual
    # patched thunks. Leave the projection, clipping and renderer untouched.
    def primitive(name,*args):
        site=r.calls[name][1][0]
        thunk=(site+5+r.get(site+1))&0xffffffff
        assert r.u.mem_read(site,1)==b'\xe8'
        return (b''.join(b'\x68'+words(x) for x in reversed(args))+
                b'\xb8'+words(thunk)+b'\xff\xd0\x83\xc4'+bytes([4*len(args)]))
    code=primitive('FxTopH',0,1,110,140,110,140,70,100)
    code+=primitive('FxTopH',0,1,140,170,140,170,70,100)
    code+=primitive('FxTopH',0,1,-64,-1,-64,-1,10,30)
    sprite=primitive('FxSprite',TILES+0x8000,316,300,300,316,130,130,146,146,16,16)
    if not r.software:code+=sprite
    code+=primitive('FxTopH',0,1,-40,20,-40,20,120,150)
    code+=primitive('FxTopH',0,1,100,200,100,200,-40,20)
    if r.software:
        # Check the sprite's transparent zero against a green background.
        # A small bottom/right clipping case keeps CPU emulation affordable.
        code+=primitive('FxTopH',0,1,290,330,290,330,120,155)
        code+=sprite
        code+=primitive('FxTopH',0,1,601,700,601,700,450,550)
    else:code+=primitive('FxTopH',0,1,200,1200,200,1200,100,960)
    # Alternating tiles force eviction on an adapter with just one slot
    # per size. Every recorded replay must use the correct tile as well.
    code+=primitive('FxTopH',0,2,30,60,30,60,60,90)
    code+=primitive('FxTopH',0,1,60,90,60,90,60,90)
    code+=primitive('FxH',0,3,370,430,370,430,20,80)
    code+=primitive('FxV',0,3,20,20,80,80,214,274)
    r.u.mem_write(SCENE,code+b'\xc3')
    world,hud,full=(va(a) for a in (0x428b40,0x46dbb0,0x42efe0))
    r.u.mem_write(world,b'\xe9'+words(SCENE-world-5))
    # The test HUD draws a magenta pixel through the live game row table.
    r.u.mem_write(hud,b'\xa1'+words(va(0x5f3ac8)+28)+b'\x66\xc7\x40\x1a\x1f\xf8\xc3')
    r.u.mem_write(full,b'\xe8'+words(SCENE-full-5)+b'\xe9'+words(hud-full-10))

def draw(r):
    before=r.flips
    n=len(r.batches)
    r.clock+=200000
    r.call('FxDraw')
    r.call('FxPresent')
    assert r.flips>before
    assert r.get(LFB+r.pitch*7+2*13)&65535==col(r,0xf81f)
    if r.software:
        def sample(x,y):return r.get(LFB+r.pitch*y+2*x)&65535
        assert not r.batches and not r.scene and not r.uploads
        assert sample(25,25)==0
        assert sample(125,85)==col(r,0x07e0)
        assert sample(45,75)==col(r,0xf800) and sample(75,75)==sample(125,85)
        assert sample(0,140)==sample(120,0)==sample(125,85)
        assert sample(308,130)==col(r,0xf800)
        assert sample(300,130)==sample(308,138)==sample(125,85)
        if r.w==640:assert sample(639,479)==sample(125,85)
        if r.settings['FrameRate']=='Original' and r.settings['DirectHUD']:
            assert sample(380,56)==sample(380,66)==col(r,0x001f)
            assert sample(250,30)==sample(260,30)==col(r,0xffff)
            return r.flips-before
        # A wall at depths 64 and 128 reaches the halfway texture seam
        # 40 pixels into a 60 pixel edge, instead of the affine 30.
        assert sample(380,56)==sample(250,30)==col(r,0xf800)
        assert sample(380,66)==col(r,0x001f) and sample(260,30)==col(r,0x07e0)
        assert sample(421,73)==sample(266,73)==col(r,0xffff)
        return r.flips-before
    batches=r.batches[n:]
    assert len(batches)==6*(r.flips-before)
    green=0x83e0 if r.texture==ARGB1555 else 0xf0f0
    red=0xfc00 if r.texture==ARGB1555 else 0xff00
    tile=struct.pack('<H',green)*4096
    assert batches[0][0]==tile and batches[2][0]==tile
    assert len(batches[0][1])==12
    assert {v[:2] for v in batches[0][1]}=={(x-.5,y-.5) for x in (110,140,170) for y in (70,100)}
    assert {v[3] for v in batches[0][1]}=={1/64}
    assert {v[6:] for v in batches[0][1]}=={(s/512,t/512) for s in (1,509) for t in (1,509)}
    assert len(batches[1][1])==6
    scale=max(1,r.min_side//16)
    sprite=(bytes(2*scale)+struct.pack('<H',red)*(15*scale))*scale
    sprite+=struct.pack('<H',green)*(240*scale*scale)
    assert batches[1][0]==sprite
    blue=0x801f if r.texture==ARGB1555 else 0xf00f
    pattern=b''.join((struct.pack('<H',a)*32+struct.pack('<H',b)*32)*32 for a,b in ((red,green),(blue,65535)))
    expected=(tile,sprite,tile,struct.pack('<H',red)*4096,tile,pattern)
    for i,item in enumerate(batches):assert item[0]==expected[i%6]
    assert {v[3] for v in batches[5][1]}=={1/64,1/128}
    points=batches[2][1]
    assert min(v[0] for v in points)==min(v[1] for v in points)==0
    assert max(v[0] for v in points)==r.w-.5 and max(v[1] for v in points)==r.h-.5
    return r.flips-before

def picker(r):
    if r.year==97:
        chat,handler,total=0x65773b,0x42f070,0x6729dc
        stubs=(0x46b440,0x426830,0x46bfc0,0x42eae0)
        startup=(0x45cf8f,0x45cfa5)
    else:
        k=r.k
        chat,handler,total=0x80d09b+0x1c08*k,0x442540+0x2e0*k,0x8427c4+0x1c10*k
        stubs=(0x4ab410+0xb80*k,0x4a5b50+0xb80*k,0x4ac330+0xb90*k,0x441e10+0x2e0*k)
        startup=(0x41f297+0x290*k,0x41f2ad+0x290*k)
    for a in stubs:r.u.mem_write(a,b'\xc3')
    r.put(chat,0xffffffff)
    def key(scan):r.invoke(handler,scan,cdecl=True)
    r.run(*startup)
    assert (r.w,r.h)==(640,480)
    draw(r)
    key(0x57)
    assert r.get(total)&65535==len(r.modes)
    table=r.get(r.va(0x4bfc38))
    node=r.get(r.va(0x4bfc44))
    for i,(w,h) in enumerate(r.modes):
        assert r.string(table+25*i)==f'{w}x{h}x16'
        assert r.get(table+25*i+21)==node
        assert r.get(node)==MODE_ID[w] and r.get(node+4)==w and r.get(node+8)==h
        node=r.get(node+16)
    assert node==0
    key(0x150)
    key(0x1c)
    assert r.w==800 and r.settings['Width']==640
    draw(r)
    assert r.settings['Width']==800
    return key

def test(r):
    r.settings['LogFile']='1'
    start(r)
    movie(r)
    menu(r)
    n=r.flips
    focus(r)
    assert r.flips==n+1
    network(r)
    setup_world(r)
    key=picker(r)
    count=len(r.uploads)
    draw(r)
    assert len(r.uploads)==count
    focus(r)
    draw(r)
    assert len(r.uploads)>count
    for rate in ('30','60','Uncapped','Original'):
        key(0x42)
        assert r.settings['FrameRate']==rate
        n=draw(r)
        assert (n>1)==(rate!='Original')
    for w in (1024,512,640,800):
        r.call('FxMode',MODE_ID[w],index=1)
        assert r.w==w
        draw(r)
        assert r.settings['Width']==w
    menu(r)
    shutdown(r)
    print('PASS',r.year,'DX6 HAL, movie, menu, DirectPlay prompts, F11, all modes, F8, scene, clipping, texture reuse, HUD, focus, release')

def constrained(r):
    # An add-in adapter where the primary has no HAL, only three modes,
    # no managed textures and a 32x32 minimum texture size.
    r.settings['LogFile']='0'
    r.settings['FrameRate']='60'
    r.modes=[(640,480),(800,600),(1024,768)]
    start(r)
    movie(r)
    menu(r)
    setup_world(r)
    key=picker(r)
    assert draw(r)>1
    recent=len(r.opened)
    count=len(r.uploads)
    r.lost=True
    r.call('FxDraw')
    r.call('FxPresent')
    r.call('FxKey')
    assert not r.lost and len(r.opened)==recent+1 and r.w==800
    assert draw(r)>1 and len(r.uploads)>count
    r.reject=1024
    key(0x57)
    key(0x150)
    key(0x1c)
    assert not r.reject and r.w==800
    assert draw(r)>1 and r.settings['Width']==800
    assert r.adapter==SECONDARY and r.count['DirectDrawEnumerateA'] in (1,2)
    assert r.count['reject.managed'] and r.count['reject.grow'] and r.count['surf.Blt']
    assert r.count['reject.writeonly'] and r.count['reject.novsync']
    menu(r)
    shutdown(r)
    print('PASS',r.year,'secondary HAL, 555, ARGB4444, restricted capabilities, lost flip, rejected F11 rollback')

def rejected(r):
    # No 16-bit alpha texture format, on either display adapter.
    assert boot(r)=='DirectDraw'
    assert r.count['d3d.CreateDevice']==2 and not r.count['MessageBoxA']
    assert r.settings['Renderer']=='Direct3D'
    assert r.attempts==['Direct3D','Direct3D','DirectDraw']
    assert all(kind in ('surf','dd') for kind,n in r.live.values())
    menu(r)
    shutdown(r)
    print('PASS',r.year,'unsupported HAL, retained preference, DirectDraw recovery and cleanup')

def directdraw(r):
    if r.display!=RGB565:r.settings['LogFile']='1'
    start(r)
    movie(r)
    menu(r)
    if r.display==RGB565:network(r)
    setup_world(r)
    key=picker(r)
    focus(r)
    assert draw(r)==1
    r.lost=True
    r.call('FxDraw')
    r.call('FxPresent')
    r.call('FxKey')
    assert not r.lost and r.w==800 and draw(r)==1
    if r.display==RGB565:
        for mode in ('30','60','Uncapped','Original'):
            key(0x42)
            assert r.settings['FrameRate']==mode
            assert (draw(r)>1)==(mode!='Original')
        assert r.settings['FrameRate']=='Original'
        for w in (512,1024):
            r.call('FxMode',MODE_ID[w],index=1)
            assert draw(r)==1 and r.settings['Width']==w
    menu(r)
    shutdown(r)
    assert r.count['d3d.CreateDevice']==0 and r.count['d3d.EnumDevices'] and not r.batches
    print('PASS',r.year,'DirectDraw', 'RGB565' if r.display==RGB565 else 'RGB555',
          'CPU scene pixels, HUD, movie, menu, focus, F11, lost flip, release')

if __name__=='__main__':
    if not __debug__:sys.exit('Run with assertions enabled')
    cases=(
        (test,{}),
        (constrained,dict(display=RGB555,texture=ARGB4444,secondary=True,restricted=True)),
        (rejected,dict(texture=RGB565)),
        (directdraw,dict(renderer='DirectDraw')),
        (directdraw,dict(renderer='DirectDraw',display=RGB555,restricted=True)),
    )
    for y in (97,69,61):
        for case,options in cases:
            r=Driver(y,**options)
            try:case(r)
            except Exception:
                print(r.year,hex(r.u.reg_read(UC_X86_REG_EIP)),r.log.decode()[-1000:])
                raise
