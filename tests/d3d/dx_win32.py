"""In-memory x86 environment for the DX6 tests. Requires Python 3 and Unicorn.
No supplied binary is executed natively. All file and desktop access from
guest code is intercepted. The original menu/mode routines run under Unicorn.
"""
from collections import Counter
from pathlib import Path
import ntpath, os, re, struct, sys
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX, UC_X86_REG_FPCW,
    UC_X86_REG_EDI, UC_X86_REG_ESI, UC_X86_REG_EIP, UC_X86_REG_ESP)

ROOT=Path(os.environ.get('DX_TEST_ROOT',Path(__file__).resolve().parents[2])).resolve()
SRC=ROOT/'src/d3d'
sys.path[:0]=[str(SRC),str(SRC/'base')]
import build, patch

STACK, API, DATA, HWND = 0x020f0000, 0x3000000, 0x4000000, 0x1234
KERNEL=0x70000000
USER=0x71000000
DDRAW=0x72000000
GLIDE=0x73000000
LIBS={'GLIDE2X.DLL':GLIDE,'DDRAW.DLL':DDRAW}
ENTRY=(ROOT/'src/glide/base/glide.inc').read_text()
GLIDE_API={f'_{name}@{n}':int(n)//4 for name,n in re.findall(r'^X\(\w+,(\w+),(\d+),',ENTRY,re.M)}
assert len(GLIDE_API)==24
ORIGINAL_ENTRY={97:0xae640,69:0xd4f20,61:0xd5c70}
REGS=(UC_X86_REG_EBX, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP)
WIN32 = dict(RegisterClassA=1, UnregisterClassA=2, CreateWindowExA=12,
    DefWindowProcA=4, DestroyWindow=1, ShowWindow=2, UpdateWindow=1,
    SetFocus=1, SetForegroundWindow=1, ShowCursor=1, SetCursor=1,
    PeekMessageA=5, DispatchMessageA=1, TranslateMessage=1, PostQuitMessage=1,
    GetKeyState=1, ExitProcess=1, SetWindowPos=7, GetModuleFileNameA=3,
    GetPrivateProfileIntA=4, WritePrivateProfileStringA=4, GetPrivateProfileStringA=6,
    lstrcmpiA=2, IsWindowVisible=1, LoadCursorA=2, GetWindowThreadProcessId=2,
    GetCurrentThreadId=0, VirtualAlloc=4, VirtualFree=3, GetProcAddress=2,
    QueryPerformanceFrequency=1, QueryPerformanceCounter=1, Sleep=1, MessageBoxA=4,
    GetFileAttributesA=1, CopyFileA=3,
    GetModuleHandleA=1, CreateFileA=7, WriteFile=5, CloseHandle=1, GetActiveWindow=0,
    GetForegroundWindow=0, GetLastError=0, SetFilePointer=4, GetTickCount=0,
    DisableThreadLibraryCalls=1, OutputDebugStringA=1, DirectDrawCreate=3,
    ReadFile=5,GetFileSize=2,LoadLibraryA=1,FreeLibrary=1,MulDiv=3)

def words(*a):
    return struct.pack('<%dI'%len(a),*(x&0xffffffff for x in a))

class Guest:
    def __init__(self, year, renderer='Direct3D'):
        self.year=year
        self.k=year==61
        self.symbols={} if year==97 else build.merge('mapping',year)
        self.calls=patch.CALLS if year==97 else build.merge('calls',year)
        self.u=u=Uc(UC_ARCH_X86,UC_MODE_32)
        u.reg_write(UC_X86_REG_FPCW,0x27f)
        self.log=bytearray()
        self.log_opens=[]
        self.log_open=False
        self.log_writable=True
        self.ini_exists=True
        self.legacy_settings=None
        self.ini_writable=True
        self.profile_calls=[]
        self.resolved=set()
        self.count=Counter()
        self.stubs={}
        self.byaddr={}
        self.heap={}
        self.visible=self.resume=False
        self.foreground=True
        self.messages=[]
        self.clock=1000000
        self.window_size=640,480
        self.settings={'Width':640, 'DirectHUD':1, 'FrameRate':'Original', 'Renderer':renderer}
        if renderer is None:del self.settings['Renderer']
        self.software=renderer=='DirectDraw'
        self.available={DDRAW}
        self.references=Counter()
        self.absent=set()
        self.loads=[]
        self.program='GTA.EXE' if year==97 else 'GTAL%d.EXE'%year
        self.path='C:\\GTA\\GTAWIN\\'+self.program
        u.mem_map(STACK-0xf0000,0x100000)
        u.mem_map(API,0x10000)
        u.mem_map(DATA,0x200000)
        self.exe=self.map_pe(ROOT/'gtawin'/self.program)
        self.bind(self.exe)
        u.hook_add(UC_HOOK_CODE,self.api,begin=API,end=API+0xefff)
    @property
    def config(self):
        return ntpath.splitext(self.path)[0]+'.INI'
    @property
    def log_path(self):
        return ntpath.splitext(self.path)[0]+'.LOG'
    @property
    def legacy_config(self):
        old='GTAWFX.INI' if self.year==97 else 'GTA%dFX.INI'%self.year
        return ntpath.join(ntpath.dirname(self.path),old)
    def select(self):
        self.run(self.exe+self.get(self.optional(self.exe)+16),self.exe+ORIGINAL_ENTRY[self.year])
        assert not self.loads
        assert {'CopyFileA','GetFileAttributesA'}<=self.resolved
        reads=[key for op,key,_ in self.profile_calls if op=='GetPrivateProfileStringA']
        assert reads[:2]==['LogFile','Renderer'],reads
        assert not any(op=='WritePrivateProfileStringA' and key=='Renderer' for op,key,_ in self.profile_calls)
    def va(self,a):
        return a if self.year==97 else self.symbols[a]
    def get(self,p):
        return int.from_bytes(self.u.mem_read(p,4),'little')
    def put(self,p,*v):
        self.u.mem_write(p,words(*v))
    def string(self,p):
        return bytes(self.u.mem_read(p,260)).split(b'\0',1)[0].decode('ascii')
    def map_pe(self,path):
        b=path.read_bytes()
        pe=struct.unpack_from('<I',b,60)[0]
        n=pe+24
        assert b[pe:pe+6]==b'PE\0\0\x4c\x01'
        base=struct.unpack_from('<I',b,n+28)[0]
        size,header=struct.unpack_from('<II',b,n+56)
        self.u.mem_map(base,(size+4095)&~4095)
        self.u.mem_write(base,b[:header])
        for i in range(struct.unpack_from('<H',b,pe+6)[0]):
            rva,count,pos=struct.unpack_from('<III',b,n+224+40*i+12)
            if count:self.u.mem_write(base+rva,b[pos:pos+count])
            h=n+224+40*i
            sec=b[h:h+8].rstrip(b'\0')
            if sec in (b'.video',b'.vstate',b'.fxcode',b'.fxdata'):
                length=(struct.unpack_from('<I',b,h+8)[0]+4095)&~4095
                self.u.mem_protect(base+rva,length,5 if sec in (b'.video',b'.fxcode') else 3)
        return base
    def optional(self,base):
        return base+self.get(base+60)+24
    def bind(self,base):
        d=base+self.get(self.optional(base)+104)
        while self.get(d+12):
            lib=self.string(base+self.get(d+12)).upper()
            assert lib!='GLIDE2X.DLL'
            pos=base+(self.get(d) or self.get(d+16))
            dest=base+self.get(d+16)
            while self.get(pos):
                sym=self.get(pos)
                name='#%d'%(sym&65535) if sym>>31 else self.string(base+sym+2)
                assert lib!='DDRAW.DLL'
                if name in WIN32:
                    target=self.stub(name,WIN32[name])
                else:
                    target=0
                self.put(dest,target)
                pos+=4
                dest+=4
            d+=20
    def stub(self,name,n):
        if name not in self.stubs:
            p=API+len(self.stubs)*16
            self.stubs[name]=p
            self.byaddr[p]=(name,n)
            self.u.mem_write(p,b'\xc2'+struct.pack('<H',4*n))
        return self.stubs[name]
    def api(self,u,pc,size,ctx):
        sp=u.reg_read(UC_X86_REG_ESP)
        name,n=self.byaddr[pc]
        a=struct.unpack('<%dI'%n,u.mem_read(sp+4,4*n)) if n else ()
        self.count[name]+=1
        if name.startswith('DirectDraw') or '.' in name:
            assert self.references[DDRAW]>0
            result=self.com(name,a)
        elif name in GLIDE_API:
            assert self.references[GLIDE]>0
            result=self.glide(name[1:].split('@')[0],a)
        else:
            result=self.windows(name,a)
        if result is not None:u.reg_write(UC_X86_REG_EAX,result)
    def windows(self,name,a):
        u=self.u
        if name=='GetModuleHandleA':
            if not a[0]:return self.exe
            return {'KERNEL32.DLL':KERNEL,'USER32.DLL':USER}[self.string(a[0]).upper()]
        if name=='LoadLibraryA':
            path=self.string(a[0]).upper()
            module=LIBS[path]
            self.loads.append(path)
            if module not in self.available:return 0
            self.references[module]+=1
            return module
        if name=='FreeLibrary':
            assert self.references[a[0]]>0
            self.references[a[0]]-=1
            return 1
        if name=='GetProcAddress':
            sym=self.string(a[1])
            assert a[0] in (KERNEL,USER) or self.references[a[0]]>0
            if sym in self.absent:return 0
            if a[0]==GLIDE:return self.stub(sym,GLIDE_API[sym])
            if a[0]==KERNEL:self.resolved.add(sym)
            if sym in ("GetWriteWatch","ResetWriteWatch"):return 0
            if a[0]==DDRAW:
                assert sym in ('DirectDrawCreate','DirectDrawEnumerateA')
            return self.stub(sym,WIN32[sym])
        if name=='GetModuleFileNameA':
            assert a[2]>len(self.path)
            u.mem_write(a[1],self.path.encode()+b'\0')
            return len(self.path)
        if name=='GetFileAttributesA':
            path=self.string(a[0])
            if path==self.config:return 0x20 if self.ini_exists else 0xffffffff
            assert path==self.legacy_config,path
            return 0x20 if self.legacy_settings is not None else 0xffffffff
        if name=='CopyFileA':
            assert self.string(a[0])==self.legacy_config and self.string(a[1])==self.config
            assert a[2]==1 and not self.profile_calls
            if self.ini_exists or self.legacy_settings is None or not self.ini_writable:return 0
            self.settings=self.legacy_settings.copy()
            self.ini_exists=True
            return 1
        if name in ('GetPrivateProfileIntA','GetPrivateProfileStringA','WritePrivateProfileStringA'):
            sec,key=self.string(a[0]),self.string(a[1])
            assert sec==('General' if key=='LogFile' else 'Video'),(sec,key)
            assert self.string(a[-1])==self.config,(self.string(a[-1]),self.config)
            self.profile_calls.append((name,key,self.string(a[2]) if a[2] and name!='GetPrivateProfileIntA' else ''))
            if name=='GetPrivateProfileIntA':return int(self.settings.get(key,a[2]))
            if name=='GetPrivateProfileStringA':
                default=self.string(a[2]) if a[2] else ''
                if key=='LogFile':assert default==''
                b=str(self.settings.get(key,default)).encode()[:a[4]-1]
                u.mem_write(a[3],b+b'\0')
                return len(b)
            value=self.string(a[2])
            if key=='LogFile':assert value=='0'
            if key=='Renderer':assert value==self.active,(value,self.active)
            if not self.ini_writable:return 0
            self.ini_exists=True
            self.settings[key]=int(value) if key=='Width' else value
        elif name=='lstrcmpiA':
            x,y=(self.string(p).lower() for p in a)
            return (x>y)-(x<y)
        elif name=='CreateFileA':
            path=self.string(a[0])
            if a[1]==0x80000000:
                assert not path.upper().endswith('.LOG')
                return 0xffffffff
            assert path==self.log_path,(path,self.log_path)
            assert self.settings.get('LogFile')=='1' and not self.log_open
            assert a[1]==0x40000000 and a[4] in (2,4)
            self.log_opens.append((path,a[4]))
            if not self.log_writable:return 0xffffffff
            self.log_open=True
            if a[4]==2:self.log.clear()
            return 0x123
        elif name=='SetFilePointer' and a[0]==0x123:
            assert self.log_open and a[1:]==(0,0,2)
            return len(self.log)
        elif name=='CloseHandle' and a[0]==0x123:
            assert self.log_open
            self.log_open=False
        elif name=='WriteFile':
            assert self.log_open and a[0]==0x123
            self.log+=u.mem_read(a[1],a[2])
            if a[3]:self.put(a[3],a[2])
        elif name=='RegisterClassA':
            self.wndproc=self.get(a[0]+4)
            assert self.wndproc and self.get(a[0]+16)==self.exe
        elif name=='CreateWindowExA':
            assert a[3]&0x80000000 and a[6:8]==(640,480)
            self.visible=True
            return HWND
        elif name=='SetWindowPos':self.window_size=a[4:6]
        elif name=='ShowWindow':self.visible=a[1] not in (0,6,7)
        elif name=='IsWindowVisible':return int(self.visible)
        elif name in ('GetForegroundWindow','GetActiveWindow'):return HWND if self.foreground else 0x4321
        elif name=='GetTickCount':return self.clock//1000
        elif name=='QueryPerformanceFrequency':self.put(a[0],1000000,0)
        elif name=='QueryPerformanceCounter':
            self.put(a[0],self.clock,0)
            self.clock+=500
        elif name=='Sleep':
            self.clock+=1000*a[0]
            if self.resume:
                assert not self.live and not self.gl_owns and not self.visible
                self.foreground=True
                self.messages.append((0x1c,1,7))
                self.resume=False
        elif name=='PeekMessageA':
            if not self.messages:return 0
            self.put(a[0],HWND,*self.messages.pop(0),0,0,0)
        elif name=='DispatchMessageA':
            sp=u.reg_read(UC_X86_REG_ESP)
            self.put(sp-12,self.get(sp),*struct.unpack('<4I',u.mem_read(a[0],16)))
            u.reg_write(UC_X86_REG_ESP,sp-12)
            u.reg_write(UC_X86_REG_EIP,self.wndproc)
            return None
        elif name in ('GetKeyState','DefWindowProcA','ShowCursor','GetLastError'):return 0
        elif name=='VirtualAlloc':
            assert a[0]==0 and a[2:]==(0x3000,4)
            p=0x6000000
            while p in self.heap:p+=0x200000
            length=(a[1]+4095)&~4095
            assert length<=0x200000
            self.heap[p]=length
            u.mem_map(p,length)
            return p
        elif name=='VirtualFree':
            assert a[1:]==(0,0x8000)
            u.mem_unmap(a[0],self.heap.pop(a[0]))
        elif name in ('ExitProcess','MessageBoxA'):
            raise AssertionError(self.string(a[1]) if name=='MessageBoxA' else 'ExitProcess')
        elif name=='DestroyWindow':assert not self.live
        return 1
    def run(self,pc,end,sp=STACK,expected=STACK):
        u=self.u
        u.reg_write(UC_X86_REG_ESP,sp)
        saved=[u.reg_read(x) for x in REGS]
        cw=u.reg_read(UC_X86_REG_FPCW)
        u.emu_start(pc,end,count=30000000)
        assert u.reg_read(UC_X86_REG_EIP)==end
        assert u.reg_read(UC_X86_REG_ESP)==expected
        assert [u.reg_read(x) for x in REGS]==saved
        assert u.reg_read(UC_X86_REG_FPCW)==cw
        return u.reg_read(UC_X86_REG_EAX)
    def invoke(self,entry,*args,cdecl=False):
        end=API+0xf000
        sp=STACK-4*(1+len(args))
        self.put(sp,end,*args)
        return self.run(entry,end,sp,sp+4 if cdecl else STACK)
    def call(self,name,*args,index=0):
        site=self.calls[name][1][index]
        if self.u.mem_read(site,1)==b'\xe9':return self.invoke(site,*args)
        assert self.u.mem_read(site,1)==b'\xe8'
        self.put(STACK,*args)
        return self.run(site,site+5)
