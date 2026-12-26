"""Exercise M17's actual EXE code and Options screen with synthetic drivers.
Each case starts a new x86 guest. No system drivers or real INI files are used.
"""
from verify_dx import Driver, boot, shutdown, menu, focus, setup_world, draw, MODE_ID
from verify_menu import install_options, choose_renderer
from dx_win32 import GLIDE
from dx_com import LFB, RGB555, RGB565

FX,D3,DD='Glide','Direct3D','DirectDraw'
# Renderer setting, expected renderer, simulated machine.
BOOTS=(
    (None,FX,dict(glide=True)),                # All three available
    ('',FX,dict(glide=True,ddraw=False)),
    (None,D3,dict()),                         # No GLIDE2X.DLL
    (None,D3,dict(glide='zero')),             # DLL but no card
    (None,D3,dict(glide='query-failed')),
    (None,D3,dict(glide='failed-open')),
    (None,D3,dict(glide='no-textures')),
    (None,D3,dict(glide='failed-lock')),
    (None,D3,dict(secondary=True)),           # Add-in HAL
    (None,DD,dict(hal=False)),                # Only software RGB
    (None,DD,dict(hal='no-d3d')),
    (None,DD,dict(hal='no-perspective')),
    (None,DD,dict(hal='no-alpha')),
    (None,DD,dict(hal='small')),
    (None,DD,dict(hal='failed-open')),
    (None,DD,dict(hal='failed-flip')),
    (None,DD,dict(glide='failed-open',texture=RGB565)),
    (DD,DD,dict(glide=True)),                 # M15's pre-existing default
    (D3,D3,dict(glide=True)),
    ('3dfx',FX,dict(glide=True)),
    ('d3D',D3,dict(glide=True)),
    ('dd',DD,dict(glide=True)),
    (FX,DD,dict()),                           # Failed explicit overrides
    (FX,DD,dict(glide='failed-open')),
    (D3,DD,dict(glide=True,hal=False)),
    (D3,DD,dict(glide=True,hal='failed-open')),
    (DD,FX,dict(glide=True,ddraw=False)),     # No DD runtime
)

def writes(r):
    return [v for op,key,v in r.profile_calls if op.startswith('Write') and key=='Renderer']

def selection(y):
    count=0
    for setting,expected,machine in BOOTS:
        r=Driver(y,renderer=setting,**machine)
        try:
            assert boot(r)==expected,r.attempts
            assert r.settings['Renderer']==(setting or expected)
            assert writes(r)==([] if setting else [expected])
            assert r.settings['LogFile']=='0' and not r.count['MessageBoxA']
            assert r.loads[0]=='GLIDE2X.DLL'
            if expected==FX:
                assert r.attempts==[FX] and not r.live
                assert r.count['_grSstQueryHardware@4']>=1
            if machine.get('glide') in ('zero','query-failed'):
                assert r.count['_grSstQueryHardware@4'] and not r.count['_grSstWinOpen@28']
            if machine.get('glide') in ('failed-open','no-textures','failed-lock'):
                assert r.attempts[0]==FX and r.attempts.count(FX)==1
                assert not r.references[GLIDE] and not r.gl_init
            if machine.get('hal') in ('small','no-alpha','no-perspective',False,'no-d3d'):
                assert D3 not in r.attempts
            if not setting and machine.get('texture')==RGB565:
                assert r.attempts==[FX,D3,D3,DD]
            if setting and setting.lower() in ('dd','directdraw') and expected==DD:
                assert r.attempts==[DD]
            shutdown(r)
        except Exception:
            print('FAIL',y,setting,expected,machine,r.loads,r.attempts,writes(r))
            raise
        count+=1
    # Partial Glide installation must not stop a usable Direct3D device.
    r=Driver(y,renderer=None,glide=True)
    r.absent.add('_grLfbUnlock@8')
    assert boot(r)==D3 and not r.count['_grGlideInit@0'] and not r.references[GLIDE]
    assert writes(r)==[D3]
    shutdown(r)
    # Read-only automatic selection should still be usable.
    r=Driver(y,renderer=None,glide=True)
    r.ini_writable=False
    assert boot(r)==FX and 'Renderer' not in r.settings
    menu(r)
    install_options(r)
    choose_renderer(r,1)
    choose_renderer(r,0)
    assert r.active==D3 and writes(r)==[FX,D3] and 'Renderer' not in r.settings
    assert [label for i,cursor,label in r.rows if i==6]==['Renderer: Direct3D']
    shutdown(r)
    # Failure of every renderer leaves no premature setting or live device.
    r=Driver(y,renderer=None,ddraw=False)
    try:boot(r)
    except AssertionError:
        assert r.count['MessageBoxA']==1 and not writes(r)
        assert not r.live and not r.references and r.count['DestroyWindow']==1
    else:raise AssertionError('Expected failure without any driver')
    print('PASS',y,count+3,'boot cases, driver priority, no-board and partial installs, overrides, cleanup and persistence')

def modes(r,widths):
    # Verify both the packed F11 table and its separate linked list.
    table=r.get(r.va(0x4bfc38))
    node=r.get(r.va(0x4bfc44))
    for i,w in enumerate(widths):
        assert r.string(table+25*i)==f'{w}x{w*3//4}x16'
        assert r.get(table+25*i+21)==node and r.get(node)==MODE_ID[w]
        assert r.get(node+4)==w and r.get(node+8)==w*3//4
        node=r.get(node+16)
    assert not node
    assert r.get(r.va(0x5f3ac0))&255==widths.index(1024 if 1024 in widths else 640)
    assert (r.w,r.h)==(640,480)

def switches(y):
    r=Driver(y,renderer=None,glide=True)
    r.modes=[(640,480),(800,600),(1024,768)]
    r.settings.update(Width=1024,FrameRate='60',LogFile='1',Other='keep')
    assert boot(r)==FX
    menu(r)
    install_options(r)
    surface=r.surface
    # A Voodoo1 has its own 565 framebuffer. Simulate a 555 desktop
    # adapter to catch stale format flags when switching either way.
    r.display=RGB555
    fx=[512,640,800]
    dx=[640,800,1024]
    modes(r,fx)
    order=[FX]
    # Alternate between Voodoo1 and DX displays with incompatible F11 lists.
    # Repeating the same switch must neither leak surfaces nor shrink tables.
    for step,name in ((1,D3),(1,DD),(1,FX),(-1,DD),(-1,D3),(-1,FX)):
        choose_renderer(r,step)
        order.append(name)
        assert r.active==name and writes(r)==order and r.attempts==order
        assert r.settings==dict(Width=1024,FrameRate='60',LogFile='1',Other='keep',
                                Renderer=name,DirectHUD=1)
        assert r.get(r.va(0x737034))==surface==r.get(r.va(0x5f3ac8))
        assert r.count['CreateWindowExA']==1 and len(r.log_opens)==1
        assert r.gl_owns==(name==FX) and r.exclusive==(name!=FX)
        assert not r.locks and not r.gl_locked
        modes(r,fx if name==FX else dx)
        r.put(surface,0xf80007e0)
        r.put(LFB,0)
        r.call('FxMenu')
        assert r.get(LFB)==(0xf80007e0 if name==FX else 0x7c0003e0)
    assert not r.live
    shutdown(r)
    print('PASS',y,'all six live switch directions, redraw, stable INI, F11 tables, log, window and surface')

def rollback(y):
    # Failure after a positive probe must release the attempted display,
    # restore the existing one, avoid persisting and mark the choice unavailable.
    for source,step,machine,target in (
            (D3,-1,dict(glide='failed-open'),FX),
            (DD,1,dict(glide='no-textures'),FX),
            (DD,1,dict(glide='failed-lock'),FX),
            (FX,1,dict(glide=True,hal='failed-flip'),D3),
            (FX,1,dict(glide=True,texture=RGB565),D3),
            (DD,-1,dict(hal='failed-open'),D3)):
        r=Driver(y,renderer=source,**machine)
        assert boot(r)==source
        menu(r)
        install_options(r)
        choose_renderer(r,step)
        assert r.active==source and r.settings['Renderer']==source and not writes(r)
        assert r.attempts[0]==r.attempts[-1]==source and target in r.attempts
        n=len(r.attempts)
        choose_renderer(r,step)
        assert any(label.endswith('(Unavailable)') for i,c,label in r.rows if i==6)
        assert len(r.attempts)==n and not writes(r)
        shutdown(r)
    print('PASS',y,'six rejected live switches, restoration and unavailable labels')

def unavailable(y):
    # From a clean INI and a working HAL, cycling through DirectDraw to
    # missing Glide then saving must not rewrite or reopen the chosen HAL.
    r=Driver(y,renderer=None)
    assert boot(r)==D3
    menu(r)
    install_options(r)
    choose_renderer(r,2)
    captions=[label for row,cursor,label in r.rows if row==6]
    assert captions==['Renderer: DirectDraw','Renderer: 3Dfx (Unavailable)','Renderer: Direct3D']
    assert r.active==D3 and r.settings['Renderer']==D3 and writes(r)==[D3]
    assert r.attempts==[D3] and r.count['d3d.CreateDevice']==1
    shutdown(r)
    # A lock can succeed even when its returned pitch cannot fit one row.
    # Require the invalid mapping to be unlocked before the failed device
    # is closed and the original renderer restored.
    for source,step,machine,target in (
            (DD,1,dict(glide='short-stride'),FX),
            (FX,1,dict(glide=True,hal='short-stride'),D3)):
        r=Driver(y,renderer=source,**machine)
        assert boot(r)==source
        menu(r)
        install_options(r)
        choose_renderer(r,step)
        assert r.active==source and r.attempts==[source,target,source]
        assert not r.locks and not r.gl_locked and not writes(r)
        if target==FX:assert r.count['_grLfbLock@24']==r.count['_grLfbUnlock@8']==1
        else:assert r.count['surf.Lock']==r.count['surf.Unlock']==1
        shutdown(r)
    print('PASS',y,'unavailable Save keeps automatic Direct3D, invalid Glide and DX mappings unlocked on rollback')

def play(y):
    # Enter gameplay from each new renderer, then recover focus and return
    # to the menu. Drive the same world and HUD hooks as verify_dx.
    for source,target in ((FX,D3),(D3,DD),(DD,FX)):
        r=Driver(y,renderer=source,glide=True)
        assert boot(r)==source
        menu(r)
        install_options(r)
        choose_renderer(r,1)
        assert r.active==target and writes(r)==[target]
        setup_world(r)
        r.call('FxMode',MODE_ID[640],index=1)
        for cycle in range(2):
            if cycle:focus(r)
            if target!=FX:
                assert draw(r)==1
                continue
            before=r.flips
            triangles=r.count['_guDrawTriangleWithClip@12']
            uploads=r.count['_guTexDownloadMipMap@12']
            r.clock+=200000
            r.call('FxDraw')
            r.call('FxPresent')
            assert r.flips==before+1
            assert r.count['_guDrawTriangleWithClip@12']>triangles
            assert r.count['_guTexDownloadMipMap@12']>uploads
            assert r.get(LFB+7*r.pitch+26)&65535==0xf81f
        menu(r)
        shutdown(r)
    print('PASS',y,'gameplay after switches, hardware texture inputs, HUD and focus')

if __name__=='__main__':
    if not __debug__:raise SystemExit('Enable Python assertions.')
    for year in (97,69,61):
        selection(year)
        switches(year)
        rollback(year)
        unavailable(year)
        play(year)
