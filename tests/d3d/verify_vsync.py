"""Exercise the shipped x86 game and driver calls in all three executables.
Requires Python and Unicorn. Driver doubles record requested sync intervals,
flip flags, fallback and one-page waits. These checks cannot measure scanout.
"""
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_ESP
from dx_com import Driver, LFB
from dx_win32 import HWND
from verify_dx import boot, menu, movie, setup_world, shutdown, focus, MODE_ID
from verify_menu import choose_renderer, install_options

GLIDE,D3D,DD='Glide','Direct3D','DirectDraw'
F8=0x42
F10,F11,ESC=0x44,0x57,0x01
LEFT_SHIFT,RIGHT_SHIFT=0x2a,0x36
WAIT,NOVSYNC=1,8
DDERR_OUTOFVIDEOMEMORY,DDERR_UNSUPPORTED=0x8876017c,0x80004001

class SyncDriver(Driver):
    def __init__(self,year,renderer,*,one_page=False,no_wait=False,**kwargs):
        super().__init__(year,renderer=renderer,glide=True,**kwargs)
        self.one_page,self.no_wait=one_page,no_wait
        self.sync=[]
        self.flip_flags=[]
        self.waited=False
        self.labels=[]
        self.replays=0
        self.pending_retry=False

    def glide(self,name,a):
        if name=='grBufferSwap':
            assert self.active==GLIDE and a in ((0,),(1,))
            self.sync.append(a[0])
        return super().glide(name,a)

    def com(self,name,a):
        if name=='surf.Flip':
            assert not self.one_page and a[2] in (WAIT,WAIT|NOVSYNC)
            self.flip_flags.append(a[2])
            if self.pending_retry:
                assert a[2]==WAIT
                self.pending_retry=False
            result=super().com(name,a)
            if not result:self.sync.append(int(not (a[2]&NOVSYNC)))
            elif self.restricted and a[2]&NOVSYNC:self.pending_retry=True
            return result
        if name=='dd.WaitForVerticalBlank':
            assert self.one_page and self.active==DD and self.exclusive
            assert a[1:]==(1,0) and not self.locks and not self.waited
            assert self.live[a[0]][0]=='dd'
            if self.lost:
                self.lost=False
                return 0x887601c2 # DDERR_SURFACELOST
            self.waited=True
            return DDERR_UNSUPPORTED if self.no_wait else 0
        if self.one_page and name=='dd.CreateSurface':
            # Reject the flipping pair as a low-memory 2D adapter might.
            d=a[1]
            caps=self.get(d+104)
            assert self.exclusive and caps&0x200 and not (caps&0x2000)
            if caps&0x10:
                assert self.get(d+20)==1
                return DDERR_OUTOFVIDEOMEMORY
            assert caps==0x200 and self.get(d+4)==1
            self.active=DD
            self.attempts.append(self.active)
            # The ordinary Lock mock maps self.back as a display buffer.
            # Only one COM reference exists here, to the primary surface.
            self.front=self.back=self.obj(a[2],'surf',dict(
                w=self.w,h=self.h,fmt=self.display,caps=caps))
            return 0
        if self.one_page and name=='surf.Unlock':
            assert a[0]==self.front
            self.sync.append(int(self.waited))
            self.flips+=1
            self.waited=False
        return super().com(name,a)

    def writes(self):
        return [v for op,k,v in self.profile_calls if k=='VSync' and op.startswith('Write')]

    def controls(self):
        # Use the native key dispatcher with the real filter and patched
        # game hotkey hook. Stub the HUD label sink and unrelated services.
        if self.year==97:
            chat,handler=0x65773b,0x42f070
            stubs=(0x46b440,0x426830,0x42eae0)
        else:
            k=self.k
            chat,handler=0x80d09b+0x1c08*k,0x442540+0x2e0*k
            stubs=(0x4ab410+0xb80*k,0x4a5b50+0xb80*k,0x441e10+0x2e0*k)
        self.handler=handler
        self.put(chat,0xffffffff)
        hud=self.va(0x46bfc0)
        for pc in (*stubs,hud):self.u.mem_write(pc,b'\xc3')
        def capture(u,pc,size,user):
            sp=u.reg_read(UC_X86_REG_ESP)
            self.labels.append(self.string(self.get(sp+4)))
        self.u.hook_add(UC_HOOK_CODE,capture,begin=hud,end=hud)

        # Bare F10 must still reach the native message replay action.
        replay={97:0x46c680,69:0x4aca60,61:0x4ad5f0}[self.year]
        def count_replay(u,pc,size,user):
            self.replays+=1
        self.u.hook_add(UC_HOOK_CODE,count_replay,begin=replay,end=replay)

    def win_key(self,scan,release=False,repeat=False):
        # Win32 can send F10 as a system key. Repeated keydown events
        # must not cause sync or message replay to oscillate.
        code=0x104 if scan==F10 else 0x100
        vk={F8:0x77,F10:0x79,F11:0x7a,ESC:0x1b,LEFT_SHIFT:0x10,RIGHT_SHIFT:0x10}[scan]
        lp=(scan<<16)|1|(0xc0000000 if release else 0x40000000 if repeat else 0)
        self.invoke(self.wndproc,HWND,code+release,vk,lp)

    def key(self,scan):
        self.win_key(scan)
        self.win_key(scan,repeat=True)
        self.win_key(scan,release=True)
        code=self.call('FxKey')
        assert code==scan and self.call('FxKey')==(scan|128) and self.call('FxKey')==0
        self.invoke(self.handler,code,cdecl=True)

    def picker_open(self):
        return self.get(self.va(0x672a78))&255

    def verify_stock_keys(self):
        assert not self.picker_open()
        self.key(F11)
        total={97:0x6729dc,69:0x8427c4,61:0x8443d4}[self.year]
        assert self.picker_open() and (self.get(total)&65535)==self.get(self.va(0x5f3aa4))
        self.key(ESC)
        assert not self.picker_open()
        self.key(F10)
        assert self.replays==1
        self.win_key(LEFT_SHIFT)
        assert self.call('FxKey')==LEFT_SHIFT
        self.key(F10)
        self.win_key(LEFT_SHIFT,release=True)
        assert self.call('FxKey')==(LEFT_SHIFT|128)
        assert self.replays==2 and not self.writes() and not self.picker_open()

    def toggle(self,shift=LEFT_SHIFT):
        n,labels,old=len(self.writes()),len(self.labels),self.replays
        self.win_key(shift)
        self.win_key(F11)
        self.win_key(F11,repeat=True)
        if shift==RIGHT_SHIFT:self.win_key(shift,release=True)
        self.win_key(F11,release=True)
        if shift==LEFT_SHIFT:self.win_key(shift,release=True)
        # The chord stays local to the window's player. The game and
        # network input path must never see an unmatched F11 release.
        assert len(self.writes())==n and len(self.labels)==labels
        assert self.call('FxKey')==shift
        assert self.call('FxKey')==(shift|128) and self.call('FxKey')==0
        assert len(self.writes())==n+1 and len(self.labels)==labels+1 and self.replays==old
        assert not self.picker_open()
        assert self.labels[-1]==('VSync: On' if self.writes()[-1]=='1' else 'VSync: Off')

    def play(self):
        setup_world(self)
        self.call('FxMode',MODE_ID[640],index=1)

    def check_frame(self,enabled,extra=False):
        before=self.flips
        self.clock+=200000
        self.call('FxDraw')
        self.call('FxPresent')
        count=self.flips-before
        assert count>0 and (count>1)==extra,(self.settings,self.active,count)
        assert self.get(LFB+self.pitch*7+26)&65535==0xf81f
        assert len(self.sync)==self.flips
        assert self.sync[before:]==[enabled]*count,(self.active,self.settings,self.sync[before:])
        assert not self.pending_retry

def check_modes(y,name):
    r=SyncDriver(y,name)
    r.settings.update(VSync='0',LogFile='1',Other='keep')
    assert boot(r)==name
    movie(r)
    menu(r)
    assert r.sync and all(r.sync)
    r.play()
    r.controls()
    r.verify_stock_keys()
    initial=len(r.opened)
    for rate in ('Original','30','60','Uncapped'):
        if rate!='Original':r.key(F8)
        assert r.settings['FrameRate']==rate
        r.check_frame(0,rate!='Original')
        r.toggle()
        assert r.labels[-1]=='VSync: On' and r.settings['VSync']=='1',r.labels
        r.check_frame(1,rate!='Original')
        if rate=='60':
            focus(r)
            initial+=1
            r.check_frame(1,True)
        r.toggle(RIGHT_SHIFT)
        assert r.labels[-1]=='VSync: Off' and r.settings['VSync']=='0'
        r.check_frame(0,rate!='Original')
        assert len(r.opened)==initial
    r.key(F10)
    assert r.replays==3 and r.writes()==['1','0']*4
    assert r.settings['Other']=='keep' and r.settings['Renderer']==name
    menu(r)
    assert r.sync[-1]==1
    shutdown(r)
    print('PASS',y,name,'driver requests, Shift+F11, stock F10/F11, F8 modes, menu, intro and focus')

def check_switch(y,name,next_name):
    r=SyncDriver(y,name)
    r.settings.update(VSync='1',FrameRate='60')
    assert boot(r)==name
    r.play()
    r.controls()
    r.check_frame(1,True)
    r.toggle()
    assert r.settings['VSync']=='0'
    menu(r)
    install_options(r)
    choose_renderer(r,1)
    assert r.active==next_name and r.sync[-1]==1
    assert [t for i,c,t in r.rows if i==7]==['VSync: Off']*2
    r.play()
    r.check_frame(0,True)
    assert r.writes()==['0'] and r.settings['FrameRate']=='60'
    stored=r.settings.copy()
    shutdown(r)
    # A new process restarts with the exact profile left by the previous
    # one. The hotkey must still work if the profile has become read-only.
    r=SyncDriver(y,next_name)
    r.settings=stored.copy()
    r.ini_writable=False
    assert boot(r)==next_name
    r.play()
    r.controls()
    r.check_frame(0,True)
    r.toggle()
    r.check_frame(1,True)
    assert r.writes()==['1'] and r.settings==stored
    shutdown(r)
    print('PASS',y,name,'to',next_name,'menu value, restart and read-only toggle')

def check_rejection(y,name):
    r=SyncDriver(y,name,restricted=True)
    assert boot(r)==name
    r.play()
    r.controls()
    assert r.flip_flags==[WAIT]
    r.check_frame(1)
    assert r.flip_flags==[WAIT,WAIT|NOVSYNC,WAIT]
    r.check_frame(1)
    assert r.flip_flags[-1]==WAIT and r.count['reject.novsync']==1
    assert 'VSync' not in r.settings and not r.writes()
    shutdown(r)
    print('PASS',y,name,'NOVSYNC rejection, sync retry, no repeated failed requests')

def check_one_page(y):
    for no_wait in (False,True):
        r=SyncDriver(y,DD,one_page=True,no_wait=no_wait)
        r.settings.update(VSync='0')
        assert boot(r)==DD
        r.play()
        r.controls()
        assert r.sync==[1]
        r.check_frame(0)
        r.toggle()
        if not no_wait:
            r.check_frame(1)
            r.key(F8)
            r.check_frame(1,True)
            # Losing the primary page at the wait must skip the copy.
            n=r.flips
            r.lost=True
            r.call('FxDraw')
            r.call('FxPresent')
            assert not r.lost and r.flips==n
            r.call('FxKey')
            assert len(r.opened)==2
            r.check_frame(1,True)
        else:
            # A driver may not support the optional vblank wait. Its
            # refusal must never stop the copy to the primary surface.
            n=r.flips
            r.call('FxDraw')
            r.call('FxPresent')
            assert r.flips==n+1 and r.settings['VSync']=='1'
            assert r.count['dd.WaitForVerticalBlank']==1
        assert not r.flip_flags and not r.count['surf.GetAttachedSurface']
        assert r.count['dd.WaitForVerticalBlank']==sum(r.sync)+int(not no_wait)
        shutdown(r)
    print('PASS',y,DD,'single-page vertical blank requests and unsupported wait')

def check_ini(y):
    # Test what Windows returned from the profile read. Only exactly
    # one character "1" can enable sync. Startup must not repair the file.
    cases=(None,'','0','1','01','10','1x','-1','true','1'*64)
    for index,value in enumerate(cases):
        name=(GLIDE,D3D,DD)[index%3]
        r=SyncDriver(y,name)
        if value is not None:r.settings['VSync']=value
        assert boot(r)==name
        r.play()
        r.check_frame(int(value=='1'))
        assert r.settings.get('VSync')==value
        assert [(op,v) for op,key,v in r.profile_calls if key=='VSync']==[
            ('GetPrivateProfileStringA','')]
        shutdown(r)
    print('PASS',y,len(cases),'VSync INI cases, exact parsing and no startup writes')

def check_network(y,name):
    r=SyncDriver(y,name)
    r.settings.update(FrameRate='60')
    assert boot(r)==name
    r.play()
    r.controls()
    # Exercise the multiplayer guards with a two-player match. No live
    # DirectPlay connection is made. F8 retains the single-player preference.
    for address in (0x657c4c,0x657c64,0x4c2dd0):r.put(r.va(address),2)
    r.check_frame(0)
    r.key(F8)
    assert r.settings['FrameRate']=='60'
    r.toggle()
    r.check_frame(1)
    # A remote player's F11, already past the Windows key queue, must not
    # activate this machine's picker or change the saved local preference.
    r.put(r.va(0x657c50),1)
    r.invoke(r.handler,F11,cdecl=True)
    r.put(r.va(0x657c50),0)
    assert not r.picker_open() and r.writes()==['1']
    r.toggle(RIGHT_SHIFT)
    r.check_frame(0)
    assert r.writes()==['1','0'] and r.settings['FrameRate']=='60'
    shutdown(r)
    print('PASS',y,name,'two-player local shortcut, remote F11 and original timing')

if __name__=='__main__':
    if not __debug__:raise SystemExit('Enable Python assertions.')
    for year in (97,69,61):
        check_ini(year)
        for name,new in ((GLIDE,D3D),(D3D,DD),(DD,GLIDE)):
            check_modes(year,name)
            check_switch(year,name,new)
            check_network(year,name)
        for name in (DD,D3D):check_rejection(year,name)
        check_one_page(year)
