"""DirectDraw 4 and Direct3D 3 COM test double for the DirectX 6 game builds.
Validates ABI, lock ownership and pitch, uploads, state and triangle inputs.
It does not rasterise, emulate a particular accelerator or model driver time.
"""
import math, struct
from uuid import UUID
from unicorn.x86_const import UC_X86_REG_EIP
from dx_win32 import Guest, WIN32, HWND, words, DDRAW, GLIDE

WIN32.update(DirectDrawEnumerateA=2)
VTABLE, OBJ, SCRATCH, LFB, TEX, CALLBACK = (0x5000000,0x5010000,0x5100000,0x5200000,0x5400000,0x5800000)
ENUM_DEPTH=SCRATCH+0xa000
RGB565=(32,64,0,16,0xf800,0x7e0,31,0)
RGB555=(32,64,0,16,0x7c00,0x3e0,31,0)
ARGB1555=(32,65,0,16,0x7c00,0x3e0,31,0x8000)
ARGB4444=(32,65,0,16,0xf00,0xf0,0xf,0xf000)
RGB=UUID('a4665c60-2673-11cf-a31a-00aa00b93356').bytes_le
HAL=UUID('84e63de0-46aa-11cf-816f-0000c020156e').bytes_le
SECONDARY=UUID('01234567-89ab-cdef-0123-456789abcdef').bytes_le
IID={UUID(k).bytes_le:v for k,v in [
    ('9c59509a-39bd-11d1-8c4a-00c04fd930c5','dd'),
    ('bb223240-e72b-11d0-a9b4-00aa00c0993e','d3d'),
    ('93281502-8cf8-11d0-89ab-00a0c9054129','tex')]}
# Method indexes and argument sizes from the x86 ddraw.h/d3d.h vtables.
# Sizes include the COM 'this' pointer.
BASE={0:('QI',3),1:('AddRef',1),2:('Release',1)}
TABLES={
    'dd1':{},
    'dd':{6:('CreateSurface',4),8:('EnumDisplayModes',5),12:('GetDisplayMode',2),
          19:('RestoreDisplayMode',1),20:('SetCooperativeLevel',3),
          21:('SetDisplayMode',6),22:('WaitForVerticalBlank',3),
          23:('GetAvailableVidMem',4),26:('TestCooperativeLevel',1)},
    'surf':{5:('Blt',6),11:('Flip',3),12:('GetAttachedSurface',3),21:('GetPixelFormat',2),
            22:('GetSurfaceDesc',2),24:('IsLost',1),25:('Lock',5),27:('Restore',1),32:('Unlock',2)},
    'd3d':{3:('EnumDevices',3),6:('CreateViewport',3),8:('CreateDevice',5)},
    'dev':{3:('GetCaps',3),5:('AddViewport',2),6:('DeleteViewport',2),8:('EnumTextureFormats',3),
           9:('BeginScene',1),10:('EndScene',1),12:('SetCurrentViewport',2),22:('SetRenderState',3),
           28:('DrawPrimitive',6),38:('SetTexture',3),40:('SetTextureStageState',4),41:('ValidateDevice',2)},
    'vp':{12:('Clear',4),17:('SetViewport2',2),20:('Clear2',7)},
    'tex':{},
}

class Driver(Guest):
    def __init__(self,year,*,display=RGB565,texture=ARGB1555,secondary=False,restricted=False,
                 renderer='Direct3D',glide=False,hal=True,ddraw=True):
        super().__init__(year,renderer)
        self.display,self.texture=display,texture
        self.secondary=secondary
        self.gl_card=glide
        self.gl_owns=self.gl_locked=self.gl_init=False
        self.gl_tiles={}
        self.gl_source=None
        self.gl_device=(1,0,2,1,1,0,2,2) # Voodoo Graphics, 2 MiB framebuffer
        self.hal=hal
        if glide:self.available.add(GLIDE)
        if not ddraw:self.available.discard(DDRAW)
        self.attempts=[]
        self.active=None
        self.exclusive=False
        self.restricted=restricted
        self.min_side=32 if restricted else 1
        self.vtables={}
        self.live={}
        self.buffers={}
        self.locks={}
        self.uploads=[]
        self.batches=[]
        self.opened=[]
        self.states={}
        self.next=OBJ
        self.callback=CALLBACK
        self.scene=self.lost=self.reject=False
        self.bound=self.current=self.adapter=0
        self.flips=0
        self.modes=[(512,384),(640,480),(800,600),(1024,768)]
        self.u.mem_map(VTABLE,0x120000)
        self.u.mem_map(LFB,0x200000)
        self.u.mem_map(TEX,0x10000)
        self.u.mem_map(CALLBACK,0x100000)
        for i,(interface,t) in enumerate(TABLES.items()):
            v=self.vtables[interface]=VTABLE+i*256
            for slot,(name,n) in {**BASE,**t}.items():
                self.put(v+4*slot,self.stub(interface+'.'+name,n))
    def obj(self,ptr,kind,surface=None):
        p=self.next
        self.next+=4
        assert self.next<SCRATCH and ptr
        self.live[p]=(kind,1)
        self.put(ptr,p)
        self.put(p,self.vtables[kind])
        if surface:self.buffers[p]=surface
        return p
    def callbacks(self,pc,args,nargs):
        # Call real guest enumeration callbacks with their stdcall ABI.
        # Stop on DDENUMRET_CANCEL and return DD_OK to the enumerator's caller.
        # Nested EnumDevices calls can occur inside DirectDrawEnumerateA.
        # Track the entire guest callback interval, including early returns.
        code=bytearray(b'\xff\x05'+words(ENUM_DEPTH))
        jumps=[]
        for a in args:
            for v in reversed(a):code+=b'\x68'+words(v)
            code+=b'\xb8'+words(pc)+b'\xff\xd0\x85\xc0\x0f\x84'
            jumps.append(len(code))
            code+=bytes(4)
        for j in jumps:struct.pack_into('<I',code,j,len(code)-j-4)
        code+=b'\xff\x0d'+words(ENUM_DEPTH)
        code+=b'\x31\xc0\xc2'+struct.pack('<H',4*nargs)
        self.u.mem_write(self.callback,bytes(code))
        self.u.reg_write(UC_X86_REG_EIP,self.callback)
        self.callback+=(len(code)+15)&~15
        assert self.callback<CALLBACK+0x100000
    def describe(self,p,w,h,fmt,buf=0,pitch=0,caps=0):
        self.u.mem_write(p,bytes(124))
        self.put(p,124,0x100f|(0x800 if buf else 0),h,w,pitch or 2*w)
        self.put(p+36,buf)
        self.put(p+72,*fmt)
        self.put(p+104,caps)
    def has_hal(self):
        return self.hal and (not self.secondary or self.adapter==SECONDARY)
    def write_caps(self,d):
        self.put(d+4,0x1fff,2,0x1ffff)
        self.put(d+100,56,0x3ff,0xffff,255,4095,4095,255,0xffff,0x0f,0x30303,0x7f,7)
        self.put(d+156,0x400,0x400,1<<20,65535,self.min_side,self.min_side,256,256)
        self.put(d+244,0xff,0x10001)
        if self.restricted:
            self.put(d+124,0x40) # GREATER_EQUAL only
            self.put(d+136,1)    # NEAREST only
        if self.hal=='no-perspective':self.put(d+132,0)
        if self.hal=='no-alpha':self.put(d+124,1)
        if self.hal=='small':self.put(d+180,64,64)
    def glide(self,name,a):
        # Track mutual exclusion even when a live switch rolls back.
        if name=='grGlideInit':
            assert not self.gl_init
            self.gl_init=True
            return 1
        assert self.gl_init
        if name=='grSstQueryHardware':
            if self.gl_card=='query-failed':return 0
            self.put(a[0],*(self.gl_device if self.gl_card!='zero' else (0,)))
        elif name=='grSstWinOpen':
            assert not self.get(ENUM_DEPTH)
            assert a[0]==HWND and a[2:]==(0,0,0,2,0)
            assert not self.gl_owns and not self.exclusive and not self.live
            self.attempts.append('Glide')
            if self.gl_card=='failed-open':return 0
            self.w={3:512,7:640,8:800,12:1024}[a[1]]
            self.h=self.w*3//4
            self.pitch=self.w*2+32
            self.opened.append((self.w,self.h))
            self.gl_owns=True
            self.active='Glide'
            self.software=False
        elif name=='grSstWinClose':
            assert self.gl_owns and not self.gl_locked
            self.gl_owns=False
            self.active=None
        elif name=='grGlideShutdown':
            assert not self.gl_owns
            self.gl_init=False
        elif name=='grSstSelect':
            assert a==(0,)
        else:
            assert self.gl_owns
            if name=='guTexMemReset':
                self.gl_tiles.clear()
                self.gl_source=None
            if name=='guTexMemQueryAvail':return 2<<20
            if name=='guTexAllocateMemory':
                if self.gl_card=='no-textures':return 0xffffffff
                slot=self.count['_guTexAllocateMemory@60']
                assert a[:2]==(0,3) and a[2]==a[3] and a[4]==11
                self.gl_tiles[slot]=(a[2],None)
                return slot
            if name=='guTexDownloadMipMap':
                side,_=self.gl_tiles[a[0]]
                assert not a[2]
                self.gl_tiles[a[0]]=side,bytes(self.u.mem_read(a[1],side*side*2))
            if name=='guTexSource':
                assert a[0] in self.gl_tiles
                self.gl_source=a[0]
            if name=='guDrawTriangleWithClip':
                assert not self.gl_locked and self.gl_tiles[self.gl_source][1]
                for ptr in a:
                    vertex=struct.unpack('<15f',self.u.mem_read(ptr,60))
                    assert all(map(math.isfinite,vertex)) and vertex[8]>0
            if name=='grLfbLock':
                assert not self.gl_locked and a[:5]==(1,1,0,0,0) and self.get(a[5])==20
                if self.gl_card=='failed-lock':return 0
                self.gl_locked=True
                stride=2 if self.gl_card=='short-stride' else self.pitch
                self.put(a[5],20,LFB,stride,0,0)
            if name=='grLfbUnlock':
                assert self.gl_locked and a==(1,1)
                self.gl_locked=False
            if name=='grBufferClear':
                assert not self.gl_locked
                self.u.mem_write(LFB,bytes(self.h*self.pitch))
            if name=='grBufferSwap':
                assert not self.gl_locked
                self.flips+=1
        return 1
    def com(self,name,a):
        u=self.u
        if name=='DirectDrawCreate':
            assert not a[2] and not self.gl_owns
            self.adapter=bytes(u.mem_read(a[0],16)) if a[0] else None
            assert self.adapter in (None,SECONDARY)
            self.obj(a[1],'dd1')
            return 0
        if name=='DirectDrawEnumerateA':
            u.mem_write(SCRATCH,SECONDARY)
            u.mem_write(SCRATCH+32,b'Display\0')
            u.mem_write(SCRATCH+64,b'Primary\0')
            u.mem_write(SCRATCH+96,b'Secondary\0')
            return self.callbacks(a[0],[(0,SCRATCH+32,SCRATCH+64,a[1]),
                (SCRATCH,SCRATCH+32,SCRATCH+96,a[1])],2)
        p=a[0]
        kind,n=self.live[p]
        interface,op=name.split('.')
        assert kind==interface
        if op=='Release':
            assert p not in self.locks
            if n==1:
                if kind=='dev':assert not self.scene
                del self.live[p]
                self.put(p,0)
            else:self.live[p]=kind,n-1
            return n-1
        if op=='AddRef':
            self.live[p]=kind,n+1
            return n+1
        if op=='QI':
            target=IID[bytes(u.mem_read(a[1],16))]
            assert (kind,target) in (('dd1','dd'),('dd','d3d'),('surf','tex'))
            if target=='d3d' and self.hal=='no-d3d':return 0x80004002
            self.obj(a[2],target,self.buffers.get(p))
        elif op=='SetCooperativeLevel':
            assert not self.get(ENUM_DEPTH)
            if a[2]&8:
                self.exclusive=False
                self.active=None
            else:
                assert not self.gl_owns and not self.exclusive
                self.exclusive=True
            assert a[1] in (0,HWND) and (a[2]&0x1011==0x1011 or a[2]&8)
        elif op=='EnumDisplayModes':
            entries=[(w,h,self.display) for w,h in reversed(self.modes)]
            entries+=[(640,480,self.display),(512,384,(32,64,0,32,0xff0000,0xff00,255,0)),(1280,960,self.display)]
            args=[]
            for i,(w,h,fmt) in enumerate(entries):
                out=SCRATCH+256*(1+i)
                self.describe(out,w,h,fmt)
                args.append((out,a[3]))
            return self.callbacks(a[4],args,5)
        elif op=='SetDisplayMode':
            assert not self.get(ENUM_DEPTH)
            assert a[1:3] in self.modes and a[3:]==(16,0,0)
            if self.reject==a[1]:
                self.reject=False
                return 0x88760078
            self.w,self.h=a[1:3]
            self.pitch=self.w*2+32
            self.opened.append((self.w,self.h))
        elif op=='GetDisplayMode':
            self.describe(a[1],self.w,self.h,self.display)
        elif op=='GetAvailableVidMem':
            if a[2]:self.put(a[2],8<<20)
            if a[3]:self.put(a[3],5<<20)
        elif op in ('RestoreDisplayMode','TestCooperativeLevel'):return 0
        elif op=='CreateSurface':
            assert not self.get(ENUM_DEPTH)
            d=a[1]
            assert self.get(d)==124 and not a[3]
            caps=self.get(d+104)
            if caps&0x200:
                assert self.get(d+20)==1 and caps&0x4218==0x4218
                assert self.exclusive
                self.software=not bool(caps&0x2000)
                self.active='DirectDraw' if self.software else 'Direct3D'
                self.attempts.append(self.active)
                self.front=self.obj(a[2],'surf',dict(w=self.w,h=self.h,fmt=self.display,caps=caps))
            else:
                assert not self.software and caps&0x1000 and self.get(d+8)==self.get(d+12)
                side=self.get(d+8)
                assert side in (8,16,32,64,128) and side>=self.min_side
                fmt=struct.unpack('<8I',u.mem_read(d+72,32))
                assert fmt==self.texture
                if self.get(d+108)&16:
                    if self.restricted:
                        self.count['reject.managed']+=1
                        return 0x80004001
                else:assert caps&0x4000
                if self.restricted and sum(1 for kind,ref in self.live.values() if kind=='tex')>=5:
                    self.count['reject.grow']+=1
                    return 0x8876017c
                self.obj(a[2],'surf',dict(w=side,h=side,fmt=fmt,caps=caps))
        elif op=='GetAttachedSurface':
            assert p==self.front and self.get(a[1])&4
            caps=0x4004 if self.software else 0x6004
            self.back=self.obj(a[2],'surf',dict(w=self.w,h=self.h,fmt=self.display,caps=caps))
        elif op=='GetPixelFormat':
            assert self.get(a[1])==32
            self.put(a[1],*self.buffers[p]['fmt'])
        elif op=='GetSurfaceDesc':
            s=self.buffers[p]
            self.describe(a[1],s['w'],s['h'],s['fmt'],caps=s['caps'])
        elif op=='CreateDevice':
            assert bytes(u.mem_read(a[1],16))==HAL and a[2]==self.back and not a[4]
            if not self.has_hal() or self.hal=='failed-open':return 0x88760032
            self.device=self.obj(a[3],'dev')
            self.bound=0
            self.states={}
        elif op=='GetCaps':
            d=a[1]
            assert self.get(d)==252
            self.write_caps(d)
        elif op=='EnumDevices':
            # Supply a software RGB device first. Its emulation caps may
            # be sufficient but must not be mistaken for a hardware HAL.
            base=SCRATCH+0x5000
            u.mem_write(base,RGB+HAL+b'Adapter\0')
            hw,sw=base+64,base+320
            empty=base+576
            for out in (hw,sw,empty):
                u.mem_write(out,bytes(252))
                self.put(out,252)
            self.write_caps(sw)
            rows=[(base,base+32,base+32,empty,sw,a[2])]
            if self.has_hal():
                self.write_caps(hw)
                rows.append((base+16,base+32,base+32,hw,sw,a[2]))
            return self.callbacks(a[1],rows,3)
        elif op=='CreateViewport':
            assert not a[2]
            self.viewport=self.obj(a[1],'vp')
        elif op in ('AddViewport','SetCurrentViewport','DeleteViewport'):
            assert a[1]==self.viewport
            if op=='SetCurrentViewport':self.current=self.viewport
        elif op=='SetViewport2':
            assert u.mem_read(a[1],20)==words(44,0,0,self.w,self.h)
        elif op in ('Clear','Clear2','Blt'):
            assert not self.scene and not self.locks
            if op!='Blt':assert p==self.current and a[3]==1
            if op=='Clear2' and self.restricted:return 0x80004001
            if op=='Blt':assert p==self.back and a[4]&0x400
            u.mem_write(LFB,bytes(self.pitch*self.h))
        elif op=='EnumTextureFormats':
            self.put(SCRATCH,*RGB565)
            self.put(SCRATCH+32,*self.texture)
            return self.callbacks(a[1],[(SCRATCH,a[2]),(SCRATCH+32,a[2])],3)
        elif op=='SetRenderState':self.states[a[1]]=a[2]
        elif op=='SetTextureStageState':self.states[a[1:3]]=a[3]
        elif op=='ValidateDevice':self.put(a[1],1)
        elif op=='SetTexture':
            if a[1]==0:
                self.bound=a[2]
                if self.bound:
                    assert self.live[self.bound][0]=='tex'
                    assert 'image' in self.buffers[self.bound]
            else:assert not a[2]
        elif op=='BeginScene':
            assert not self.scene and not self.locks and self.current==self.viewport
            self.scene=True
        elif op=='EndScene':
            assert self.scene and not self.locks
            self.scene=False
        elif op=='DrawPrimitive':
            assert self.scene and self.bound and self.bound in self.live and not self.locks
            assert a[1:3]==(4,0x1c4) and a[4] and a[4]%3==0
            vertices=list(struct.iter_unpack('<4fII2f',u.mem_read(a[3],32*a[4])))
            for x,y,z,rhw,color,spec,s,t in vertices:
                assert all(map(math.isfinite,(x,y,z,rhw,s,t)))
                assert 0<=x<=self.w and 0<=y<=self.h and 0<=z<=1 and rhw>0,(x,y,z,rhw)
            self.batches.append((self.buffers[self.bound]['image'],vertices))
        elif op=='Lock':
            assert p not in self.locks and a[1]==0 and self.get(a[2])==124 and not a[4]
            if self.restricted and a[3]&0x20:
                self.count['reject.writeonly']+=1
                return 0x80070057
            s=self.buffers[p]
            if p==self.back:
                assert not self.scene
                buf,pitch=LFB,self.pitch
                if self.hal=='short-stride' and not self.software:pitch=2
            else:
                assert s['caps']&0x1000
                assert not self.bound or self.buffers[self.bound] is not s
                buf,pitch=TEX,2*s['w']+12
                u.mem_write(buf,b'\xad'*(s['h']*pitch+16))
            self.locks[p]=(buf,pitch)
            self.describe(a[2],s['w'],s['h'],s['fmt'],buf,pitch,s['caps'])
        elif op=='Unlock':
            assert not a[1]
            buf,pitch=self.locks.pop(p)
            if buf==TEX:
                s=self.buffers[p]
                data=bytes(u.mem_read(buf,pitch*s['h']+16))
                for y in range(s['h']):assert data[y*pitch+s['w']*2:(y+1)*pitch]==b'\xad'*12
                assert data[-16:]==b'\xad'*16
                image=b''.join(data[y*pitch:y*pitch+s['w']*2] for y in range(s['h']))
                s['image']=image
                self.uploads.append(image)
        elif op=='Flip':
            assert p==self.front and not a[1] and not self.scene and not self.locks
            if self.restricted and a[2]&8:
                self.count['reject.novsync']+=1
                return 0x80070057
            if self.hal=='failed-flip' and not self.software:return 0x887601c2
            if self.lost:
                self.lost=False
                return 0x887601c2
            self.flips+=1
        elif op=='IsLost':return 0
        else:raise AssertionError((name,a))
        return 0
