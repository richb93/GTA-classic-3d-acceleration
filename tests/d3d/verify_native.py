"""Exercise the five original Win32 software raster entries through the
game hooks. The atlas, palette, shadow table and positions are synthetic."""
from unicorn import UC_HOOK_CODE
from verify_dx import Driver, TILES, PAL, SCENE, DATA, MODE_ID, LFB, RGB565, RGB555
from verify_dx import start, setup_world, words, shutdown, col

def test(y,display):
    r=Driver(y,renderer='DirectDraw',display=display)
    r.settings['LogFile']='1'
    start(r)
    setup_world(r)
    shadow=DATA+0x30000
    r.put(r.va(0x7829f8),shadow)
    # The stock shadow routine looks up individual 5/6-bit components.
    r.u.mem_write(shadow,bytes((a+b)//2 for a in range(256) for b in range(256)))
    # In this test the sprite is red except for the top-left index zero.
    for row in range(1,16):r.u.mem_write(TILES+0x8000+row*256,b'\2'*16)
    targets=set()
    counts={}
    def visit(u,pc,size,ctx):
        assert r.get(r.va(0x5f3ac8))
        counts[pc]=counts.get(pc,0)+1
    def call(name,*args):
        at,sites=r.calls[name]
        if at not in targets:
            targets.add(at)
            r.u.hook_add(UC_HOOK_CODE,visit,begin=at,end=at)
        site=sites[0]
        thunk=(site+5+r.get(site+1))&0xffffffff
        return (b''.join(b'\x68'+words(x) for x in reversed(args))+
                b'\xb8'+words(thunk)+b'\xff\xd0\x83\xc4'+bytes([4*len(args)]))
    def frame(w,h):
        counts.clear()
        r.call('FxMode',MODE_ID[w],index=1)
        code=call('FxTopH',0,1,10,90,10,90,10,90)
        code+=call('FxSprite',TILES+0x8000,36,20,20,36,20,20,36,36,16,16)
        code+=call('FxSpriteAlt',TILES+0x8000,56,40,40,56,20,20,36,36,16,16)
        code+=call('FxSlope',0,2,170,120,120,170,20,20,70,70,63,0,0,63,0,0,63,63)
        code+=call('FxH',0,2,-20,20,-20,20,-10,10)
        code+=call('FxV',0,2,100,100,135,135,-14,14)
        code+=call('FxTopV',0,2,100,100,135,135,w-14,w+14)
        code+=call('FxTopH',0,2,w-20,w+20,w-20,w+20,h-10,h+10)
        r.u.mem_write(SCENE,code+b'\xc3')
        r.u.ctl_remove_cache(SCENE,SCENE+len(code)+1)
        r.clock+=200000
        r.call('FxDraw')
        assert not any(r.u.mem_read(r.va(0x5f3ac8),h*4))
        r.call('FxPresent')
        assert len(targets)==5 and targets==set(counts) and sum(counts.values())==8,counts
        def sample(x,y):return r.get(LFB+r.pitch*y+2*x)&65535
        assert sample(0,0)==sample(w-1,h-1)==sample(0,110)==sample(w-1,110)==col(r,0xf800)
        assert sample(130,40)==sample(28,28)==col(r,0xf800)
        assert sample(20,20)==sample(40,20)==col(r,0x07e0)
        assert sample(48,28)==col(r,(15<<11)|(31<<5)),hex(sample(48,28))
        assert sample(400,150)==0
        assert b'GUARD FAIL' not in r.log
    for w in (640,512,800,1024):frame(w,w*3//4)
    shutdown(r)
    assert b'Original Windows software rasteriser.' in r.log
    print('PASS',y,'565' if display==RGB565 else '555','all five native entries, edge clipping, slope, masked and translucent sprites, cleared rows, four resolutions')
if __name__=='__main__':
    for y in (97,69,61):
        for display in (RGB565,RGB555):test(y,display)
