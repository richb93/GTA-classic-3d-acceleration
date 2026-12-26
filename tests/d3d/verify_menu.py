"""Run the stock Options dispatcher, both adjustment jump tables and native
16-bit caption and key drawing in the shipped x86 EXEs. Use generated test
glyphs or pass the installed GTADATA directory for original menu fonts.
Sound, player file I/O, background and stock caption formatting are stubbed.
"""
import struct,sys
from pathlib import Path
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_EIP,UC_X86_REG_ESP
from dx_win32 import DATA
from dx_com import Driver
from verify_dx import boot,start,shutdown

UP,DOWN,LEFT,RIGHT,ENTER,ESC=1,2,4,8,16,32
TEXT,KEY=DATA+0x100000,DATA+0x140000

def test_font(start):
    count,h,w=(13,72,64) if start==1 else (94,30,11)
    data=bytearray((count,h))
    for i in range(count):
        data.append(w)
        # F_KEY has 72 rows but visible artwork only on rows 20 to 52.
        data.extend(((i+start)>>(x%8)&1) if start!=1 or 20<=x//w<=52 else 0
                    for x in range(w*h))
    return data

def load_font(r,path,base,start,slot):
    b=path.read_bytes() if path else test_font(start)
    n,h=b[:2]
    assert len(b)<0x30000 and h in (30,72)
    r.put(slot,base)
    r.u.mem_write(base,bytes((n,h,start,0)))
    r.put(base+8,base+0x800)
    r.u.mem_write(base+0x800,b'\xff'*512)
    r.u.mem_write(base+0x1000,bytes(b))
    p=2
    glyphs={}
    for i in range(n):
        w=b[p]
        p+=1
        r.u.mem_write(base+12+5*i,struct.pack('<BI',w,base+0x1000+p))
        glyphs[chr(start+i)]=w,b[p:p+w*h]
        p+=w*h
    if start==33:
        w=glyphs['n'][0]
        glyphs[' ']=w,bytes(w*h)
    return glyphs,h

def install_options(r,fonts=None):
    """Prepare the Options screen after entering the 640x480 menu mode."""
    r.rows=[]
    r.surface=r.get(r.va(0x737034))
    r.cursor=r.va(0x4cb880)
    r.put(r.cursor,1)
    r.put(r.va(0x4ca9c0),9)
    if r.year==97:
        r.opts,fmt,ptr,stride=0x4caa90,0x4ad850,0x57ec48,0x57faec
        stubs=(0x457dc0,0x4ad9c0,0x455a50,0x455a60,0x458200,
               0x458230,0x4887f0,0x41f6e0,0x41e370,0x41e9c0,0x45ccc0,0x488350,0x499200)
        for f in (0x4ada60,0x4ade70,0x4adad0):
            r.u.mem_write(f,b'\xb8\xf1\x03\0\0\xc3')
        r.put(0x6552cc,0)
    else:
        def p(a,b):return b if r.year==61 else a
        r.opts,fmt=p(0x56f290,0x570e98),p(0x4d0e40,0x4d1b60)
        ptr,stride=p(0x570748,0x572350),p(0x84a134,0x84bd58)
        stubs=(0x4019ab,p(0x4370f0,0x4373c0),
               p(0x4397d0,0x439aa0),p(0x437960,0x437c30),p(0x4029e1,0x402a31),
               0x4014e7,p(0x437fd0,0x4382a0),p(0x437f50,0x438220),p(0x402e6e,0x402ec8))
        r.put(p(0x5604fc,0x562104),0)
    r.put(r.opts,0x00020303,0)
    r.put(stride,640)
    r.font,r.font_height=load_font(r,fonts and fonts/'f_mtext.fon',TEXT,33,ptr)
    r.key,r.key_height=load_font(r,fonts and fonts/'f_key.fon',KEY,1,ptr+12)
    r.put(ptr+8,TEXT)
    for f in (*stubs,fmt):r.u.mem_write(f,b'\x31\xc0\xc3')
    def capture(u,pc,size,ctx):
        sp=u.reg_read(UC_X86_REG_ESP)
        row,cursor,addr=struct.unpack('<III',u.mem_read(sp+4,12))
        r.rows.append((row,cursor,r.string(addr)))
    row=r.va(0x41efc0)
    r.u.hook_add(UC_HOOK_CODE,capture,begin=row,end=row)
    r.first=r.clock//1000


def choose_renderer(r,step):
    """Enter Options on row 6, step left or right, then press Save."""
    r.put(r.va(0x4ca9c0),9)
    r.put(r.cursor,6)
    r.rows=[]
    for _ in range(abs(step)):
        r.call('FxFrontEnd',RIGHT if step>0 else LEFT)
    r.call('FxFrontEnd',ENTER)

class Options(Driver):
    def writes(self,field="Renderer"):
        return [v for op,key,v in self.profile_calls if op.startswith('Write') and key==field]

    def pixels(self,x,y,glyphs,h,label):
        letters=[glyphs[c] for c in label]
        width=sum(w for w,_ in letters)
        assert x+width<=640 and y+h<=480
        for i in range(h):
            expected=b''.join(b'\xff\xff' if v else b'\0\0' for w,pix in letters for v in pix[i*w:(i+1)*w])
            if y+i>=480-self.font_height:
                # The last two transparent rows of the row-7 key share
                # the footer rectangle. Test its untouched pixels below.
                assert not any(expected)
                continue
            actual=self.u.mem_read(self.surface+((y+i)*640+x)*2,width*2)
            assert actual==expected,(self.year,label,x,y,i,actual[:25],expected[:25])

    def frame(self,keys,cursor,value,switch=None,sync=None):
        self.rows=[]
        self.surface=self.get(self.va(0x737034))
        self.u.mem_write(self.surface,bytes(640*480*2))
        footer=self.surface+640*(480-self.font_height)*2
        guard=b'\x25\x53'*(640*self.font_height)
        self.u.mem_write(footer,guard)
        now=self.clock//1000
        before,driver=self.flips,self.active
        self.call('FxFrontEnd',keys)
        assert self.active==(switch or driver)
        # A newly opened backend also presents the current menu once.
        assert self.flips==before+1+int(bool(switch))
        assert self.clock//1000>=now+40
        exiting=bool(keys & (ENTER|ESC))
        assert self.get(self.va(0x4ca9c0))==(7 if exiting else 9)
        assert self.get(self.cursor)==(1 if exiting else cursor)
        assert [(i,c) for i,c,_ in self.rows]==[(i,cursor) for i in range(1,8)],self.rows
        assert self.rows[5][2]=='Renderer: '+value,self.rows
        assert self.rows[6][2] in ('VSync: On','VSync: Off'),self.rows
        if sync is not None: assert self.rows[6][2]==('VSync: On' if sync else 'VSync: Off')
        for i in (5,6):
            self.pixels(196,224+i*self.font_height,self.font,self.font_height,self.rows[i][2])
        assert self.u.mem_read(footer,len(guard))==guard
        phase=((now-self.first)//83+(self.year==97))%13
        self.pixels(116,200+(cursor-1)*self.font_height,self.key,self.key_height,chr(phase+1))

    def reopen(self,expected):
        self.put(self.va(0x4ca9c0),9)
        self.frame(UP,7,expected)
        self.frame(UP,6,expected)

    def fallback(self,fonts):
        # A saved Glide preference on a system with only DirectX should
        # survive a Cancel and also a Save of an unrelated option.
        self.settings['VSync']='1'
        active=boot(self)
        assert active in ('Direct3D','DirectDraw')
        self.call('FxMode',-1,index=1)
        install_options(self,fonts)
        label='3Dfx (Unavailable)'
        self.frame(UP,7,label,sync=True)
        self.frame(UP,6,label)
        self.frame(RIGHT,6,'Direct3D')
        self.frame(ESC,6,label)
        self.reopen(label)
        self.frame(UP,5,label)
        self.frame(RIGHT,5,label)
        self.frame(ENTER,5,label,sync=True)
        self.put(self.va(0x4ca9c0),9)
        self.frame(UP|LEFT,7,label,sync=False)
        self.frame(ENTER,7,label,sync=False)
        assert self.writes('VSync')==['0']
        assert not self.writes() and self.settings['Renderer']=='Glide'
        shutdown(self)
        print('PASS',self.year,'unavailable saved preference remains visible and unchanged')

    def glide_only(self,fonts):
        # Exercise the longest two labels on a system without DirectX.
        assert boot(self)=='Glide'
        self.call('FxMode',-1,index=1)
        install_options(self,fonts)
        self.frame(UP,7,'3Dfx')
        self.frame(UP,6,'3Dfx')
        self.frame(RIGHT,6,'Direct3D (Unavailable)')
        self.frame(RIGHT,6,'DirectDraw (Unavailable)')
        self.frame(ENTER,6,'3Dfx')
        assert not self.writes() and self.active=='Glide'
        shutdown(self)
        print('PASS',self.year,'Glide-only system, both unavailable DirectX labels fit')

    def lost_page(self,fonts):
        # Lose the final Options flip. The display must recover before
        # attempting the requested backend on the next main-menu frame.
        start(self)
        self.call('FxMode',-1,index=1)
        install_options(self,fonts)
        self.frame(UP,7,'Direct3D')
        self.frame(UP|RIGHT,6,'DirectDraw')
        self.lost=True
        self.call('FxFrontEnd',ENTER)
        assert not self.lost and not self.writes()
        assert self.get(self.va(0x4ca9c0))==7 and self.active=='Direct3D'
        # Blank main-menu strings, skip logo blits and network discovery.
        labels={97:(0x4ca9b8,0x4cb8a0),69:(0x56f1b4,0x56ffa8,0x56f21c),
                61:(0x570dbc,0x571a48,0x570e24)}
        for address in labels[self.year]:self.put(address,DATA+0x1f0000)
        if self.year!=97:
            for address in (0x401514,0x4026da if self.year==69 else 0x402720):
                self.u.mem_write(address,b'\x31\xc0\xc3')
        self.rows=[]
        self.call('FxFrontEnd',0)
        assert not self.rows and self.active=='DirectDraw'
        assert self.writes()==['DirectDraw']
        shutdown(self)
        print('PASS',self.year,'lost Options flip, deferred switch and no extra row on main menu')

    def vsync(self,fonts):
        d3d,dd='Direct3D','DirectDraw'
        self.settings['VSync']='0'
        start(self)
        self.call('FxMode',-1,index=1)
        install_options(self,fonts)
        # Native navigation wins before an adjustment on the same frame.
        self.frame(UP|RIGHT,7,d3d,sync=True)
        # Advance through every key glyph at row 7, checking all footer
        # pixels even where the transparent part of the glyph overlaps.
        for phase in range(1,13):
            self.clock=(self.first+83*phase)*1000
            self.frame(0,7,d3d,sync=True)
        self.frame(LEFT|RIGHT,7,d3d,sync=True)
        self.frame(LEFT,7,d3d,sync=False)
        self.frame(RIGHT,7,d3d,sync=True)
        self.frame(UP|RIGHT,6,dd,sync=True)
        self.frame(ESC,6,d3d,sync=False)
        assert not self.writes('VSync') and not self.writes()
        # Save both fields together and retain the new setting in Options.
        self.put(self.va(0x4ca9c0),9)
        self.frame(UP,7,d3d,sync=False)
        self.frame(LEFT,7,d3d,sync=True)
        self.frame(UP|RIGHT,6,dd,sync=True)
        assert not self.writes('VSync') and not self.writes()
        self.frame(ENTER,6,dd,switch=dd,sync=True)
        assert self.writes('VSync')==['1'] and self.writes()==[dd]
        self.put(self.va(0x4ca9c0),9)
        self.frame(UP,7,dd,sync=True)
        self.frame(RIGHT,7,dd,sync=False)
        self.frame(ENTER|RIGHT,7,dd,sync=False)
        assert self.writes('VSync')==['1','0'] and self.writes()==[dd]
        # A VSync-only change doesn't reopen the display or touch F8.
        assert self.settings['VSync']=='0' and self.settings['FrameRate']=='Original'
        shutdown(self)
        print('PASS',self.year,'VSync both ways, footer guard, Cancel, combined Save and stand-alone Save')

    def exercise(self,fonts):
        start(self)
        self.call('FxMode',-1,index=1)
        install_options(self,fonts)
        d3d,dd,fx='Direct3D','DirectDraw','3Dfx (Unavailable)'
        self.frame(0,1,d3d)
        self.frame(UP,7,d3d,sync=False)
        self.frame(DOWN,1,d3d)
        for row in range(2,5): self.frame(DOWN,row,d3d)
        self.frame(RIGHT,4,d3d)
        assert (self.get(self.opts+3)&255)==1
        self.frame(DOWN,5,d3d)
        self.frame(LEFT,5,d3d)
        assert (self.get(self.opts+7)&255)==1
        self.frame(DOWN|LEFT,6,fx)
        assert (self.get(self.opts+7)&255)==1
        self.frame(LEFT|RIGHT,6,fx)
        self.frame(LEFT,6,dd)
        self.frame(RIGHT,6,fx)
        self.frame(ENTER,6,d3d)
        assert not self.writes()
        self.reopen(d3d)
        self.frame(RIGHT,6,dd)
        self.frame(ESC,6,d3d)
        assert not self.writes()
        self.reopen(d3d)
        self.frame(ENTER,6,d3d)
        assert not self.writes()
        self.reopen(d3d)
        self.frame(RIGHT,6,dd)
        self.frame(UP,5,dd)
        self.frame(ENTER,5,dd,switch=dd)
        assert self.writes()==[dd],self.writes()
        self.reopen(dd)
        self.frame(ENTER,6,dd)
        assert self.writes()==[dd]
        shutdown(self)
        assert not self.writes('VSync') and 'VSync' not in self.settings
        print('PASS',self.year,'native Options, 7 rows, key timing, Music Mode, Transparency, renderer availability, Cancel and Save')

if __name__=='__main__':
    if not __debug__ or len(sys.argv)>2:raise SystemExit(__doc__)
    fonts=Path(sys.argv[1]) if len(sys.argv)==2 else None
    for year in (97,69,61):
        try:
            test=Options(year)
            test.exercise(fonts)
            test=Options(year,renderer='Glide')
            test.fallback(fonts)
            test=Options(year,renderer='Glide',glide=True,ddraw=False)
            test.glide_only(fonts)
            test=Options(year)
            test.lost_page(fonts)
            test=Options(year)
            test.vsync(fonts)
        except Exception:
            print('EIP',hex(test.u.reg_read(UC_X86_REG_EIP)),getattr(test,'rows',[]))
            raise
