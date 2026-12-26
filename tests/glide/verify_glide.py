"""Exercise embedded Glide, settings migration and opt-in logging in guest x86.

No filesystem calls from the game reach the host. The mock profile and
existing log are kept in memory, including a sentinel for unwanted truncation.
"""
from pathlib import Path
from struct import pack, unpack
import sys
import re
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_ESP as SP, UC_X86_REG_EAX as AX, UC_X86_REG_EIP as IP

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
sys.path.insert(0,str(ROOT/'src/d3d'))
from pe import PE, u32
from world import mapping
HEAP, LFB, PITCH = 0x4000000, 0x4200000, 2048
# Number of controllers, board type, framebuffer MiB, revision, TMUs, SLI.
# Expected F11 modes use two colour pages and no depth buffer.
BOARDS = {
    'small':((1,0,1,0x02,1,0),2), 'V1':((1,0,2,0x02,1,0),3),
    'V1-4':((1,0,4,0x02,1,0),3), 'V2':((1,3,4,0x102,2,0),4),
    'SLI':((2,3,2,0x102,2,1),4), 'H3':((1,0,2,0x1000,1,0),4),
}
PROGRAM = {'97':'GTA.EXE','69':'GTAL69.EXE','61':'GTAL61.EXE'}
MODULES = {'KERNEL32.DLL':0x7111, 'USER32.DLL':0x7222}
DECL = (ROOT / 'src/glide/base/glide.inc').read_text()
GLIDE = {f'_{name}@{n}':int(n)//4 for name,n in re.findall(r'^X\(\w+,(\w+),(\d+),', DECL, re.M)}
assert len(GLIDE) == 24
API, STOP, STACK, INSTANCE = 0x3000000, 0x2000000, 0x20f0000, 0x2001000
WIN = dict(GetModuleHandleA=1, LoadLibraryA=1, GetProcAddress=2, FreeLibrary=1,
           CreateFileA=7, WriteFile=5, CloseHandle=1, RegisterClassA=1, CreateWindowExA=12,
           SetForegroundWindow=1, SetFocus=1, GetModuleFileNameA=3, GetPrivateProfileIntA=4,
           GetPrivateProfileStringA=6, DestroyWindow=1, MessageBoxA=4, ExitProcess=1,
           GetTickCount=0, GetActiveWindow=0, SetFilePointer=4, GetForegroundWindow=0,
           PeekMessageA=5, lstrcmpiA=2, GetFileAttributesA=1, CopyFileA=3,
           WritePrivateProfileStringA=4, VirtualAlloc=4, VirtualFree=3, SetWindowPos=7)

def run(year, missing=None, *, log=None, migrate=False, renamed=False, readonly=False,
        board='V2', renderer='Glide', menu=False):
    u = Uc(UC_ARCH_X86, UC_MODE_32)
    exe = PE(ROOT/'gtawin'/PROGRAM[year])
    base = exe.base
    assert base==0x400000 and not exe.is_dll
    assert not (set(exe.imports) & {'GLIDE2X.DLL','DDRAW.DLL'})
    path = 'C:\\GTA\\GTAWIN\\'
    filename = 'Game Test.EXE' if renamed else PROGRAM[year]
    stem = path + filename.rsplit('.',1)[0]
    ini, logfile = stem+'.INI', stem+'.LOG'
    old = path+('GTAWFX' if year=='97' else f'GTA{year}FX')+'.INI'
    profile = {('Video','Unrelated'):'preserved'}
    if renderer is not None:profile['Video','Renderer']=renderer
    if log is not None:
        profile['General','LogFile']=log
    profiles = {old:profile.copy()} if migrate else {ini:profile.copy()}
    enabled = log=='1'
    original_log = b'Previous log contents\r\n'
    output = bytearray(original_log)
    handle = 0x5757
    opened = False
    writes, windows = [], []
    uploads, bindings, triangles = [], [], []
    loaded = initialized = displaying = locked = allocated = False
    loads = 0
    config, mode_count = BOARDS[board]
    u.mem_map(base,len(exe.buf))
    u.mem_write(base,exe.data[:u32(exe.data,exe.opt+60)])
    for rva,n,stored,offset,flags in exe.sec.values():
        if stored:u.mem_write(base+rva,exe.data[offset:offset+stored])
    u.mem_map(STOP,0x100000)
    u.mem_map(API,0x10000)
    if menu:u.mem_map(HEAP,0x200000)
    u.mem_map(LFB,0x200000)
    def put(p,*args): u.mem_write(p,pack('<%dI'%len(args),*args))
    def get(p): return unpack('<I',u.mem_read(p,4))[0]
    def string(p): return bytes(u.mem_read(p,192)).split(b'\0')[0].decode('ascii')
    put(INSTANCE,0x400000)
    stubs, calls, resolved, errors = {}, [], [], []
    for name,n in (WIN | GLIDE).items():
        p = API + 16*len(stubs)
        u.mem_write(p,b'\xc2'+pack('<H',4*n))
        stubs[p] = (name,n)
    addr = {v[0]:k for k,v in stubs.items()}
    # Native imports are available at process startup. Unused imports are
    # represented by a trap stub. The selector resolves its extra Windows
    # APIs with GetProcAddress before entering the chosen renderer.
    def stub(name):
        if name not in addr:
            p = API + 16*len(stubs)
            assert p < API+65536
            stubs[p]=(name,0)
            addr[name]=p
            u.mem_write(p,b'\xcc')
        return addr[name]
    for mod,entries in exe.imports.items():
        for name,slot in entries:
            if isinstance(name,str):put(base+slot,stub(name))
    rw = base+exe.sec['.fxdata'][0]
    entry = base+u32(exe.data,exe.opt+16)
    original = base+get(rw+0x604)
    slots={}
    pos=rw+0x408
    while get(pos):
        sym=string(base+get(pos)+2)
        assert sym not in slots
        slots[sym]=pos
        pos+=4
    assert len(slots)==(50 if year=='97' else 53)
    settings=[]
    def api(u,p,length,data):
        nonlocal opened, loads, loaded, initialized, displaying, locked, allocated
        name,n = stubs[p]
        a = unpack('<%dI'%n,u.mem_read(u.reg_read(SP)+4,n*4)) if n else ()
        assert name in WIN or name in GLIDE,('Unexpected guest call',name)
        calls.append(name)
        r = 1
        if name=='GetModuleHandleA': r = MODULES[string(a[0]).upper()] if a[0] else base
        if name=='lstrcmpiA': r = int(string(a[0]).lower()!=string(a[1]).lower())
        if name=='LoadLibraryA':
            lib=string(a[0]).upper()
            if lib=='DDRAW.DLL':
                r=0  # No DirectX driver in this fixture.
            else:
                assert lib=='GLIDE2X.DLL' and not loaded
                loads+=1
                loaded=missing!='driver'
                r=0x7777 if loaded else 0
        if name=='GetProcAddress':
            sym = string(a[1])
            if a[0] in MODULES.values():
                assert sym.isidentifier() and not sym.startswith('DirectDraw')
                r = 0 if sym=='GetWriteWatch' else stub(sym)
            else:
                assert a[0]==0x7777 and loaded and not initialized
                assert sym==list(GLIDE)[len(resolved)%len(GLIDE)]
                resolved.append(sym)
                r = 0 if sym==missing else addr[sym]
        if name=='FreeLibrary':
            assert a[0]==0x7777 and loaded and not initialized and not displaying and not locked
            loaded=False
        if name in GLIDE:
            assert loaded
            if name=='_grGlideInit@0':
                assert not initialized and resolved[-len(GLIDE):]==list(GLIDE)
                initialized=True
            elif name=='_grGlideShutdown@0':
                assert initialized and not displaying
                initialized=False
            elif name=='_grSstQueryHardware@4':
                assert initialized and not displaying
                if missing=='query':r=0
                elif missing=='board' or (missing=='removed' and loads>1):put(a[0],0)
                else:put(a[0],*config)
            elif name=='_grSstSelect@4':
                assert initialized and loads>1 and not displaying and a[0]==0
            elif name=='_grSstWinOpen@28':
                assert initialized and loads>1 and not displaying
                assert a[1] in (3,7,8,12) and a[2:]==(0,0,0,2,0),a
                windows.append(a[1])
                displaying=missing!='open'
                r=int(displaying)
            elif name=='_grSstWinClose@0':
                assert displaying and not locked
                displaying=False
            else:
                assert displaying
                if name=='_guTexMemQueryAvail@4':r=2<<20
                if name=='_guTexAllocateMemory@60':
                    r=0xffffffff if missing=='texture' else calls.count(name)
                if name=='_guTexDownloadMipMap@12':
                    assert menu and not a[2]
                    assert u.mem_read(a[1],64*64*2)==b'\xe0\x83'*(64*64)
                    uploads.append(a[0])
                if name=='_guTexSource@4':
                    assert a[0] in uploads
                    bindings.append(a[0])
                if name=='_guDrawTriangleWithClip@12':
                    assert not locked and bindings
                    triangles.append(tuple(unpack('<2f',u.mem_read(q,8)) for q in a))
                if name=='_grLfbLock@24':
                    assert not locked and a[:5]==(1,1,0,0,0)
                    assert get(a[5])==20
                    put(a[5],20,0 if missing=='null' else LFB,
                        1024 if missing=='pitch' else PITCH,
                        int(missing=='format'),int(missing=='origin'))
                    locked=missing!='lock'
                    r=int(locked)
                if name=='_grLfbUnlock@8':
                    assert locked and a==(1,1)
                    locked=False
                    r=int(missing!='unlock')
                if name=='_grBufferSwap@4':assert not locked and a[0] in (0,1)
        if name=='VirtualAlloc':
            assert menu and not allocated and a[1]<=0x200000
            allocated=True
            r=HEAP
        if name=='VirtualFree':
            assert allocated and a==(HEAP,0,0x8000)
            allocated=False
        if name=='GetModuleFileNameA':
            buf=(path+filename).encode('ascii')
            assert not a[0] and len(buf)<a[2]
            u.mem_write(a[1],buf+b'\0')
            r = len(buf)
        if name=='GetFileAttributesA':
            assert string(a[0])==ini,string(a[0])
            r = 0xffffffff if ini not in profiles else (1 if readonly else 32)
        if name=='CopyFileA':
            assert migrate and ini not in profiles
            assert (string(a[0]),string(a[1]),a[2])==(old,ini,1)
            profiles[ini]=profiles[old].copy()
        if name.startswith('GetPrivateProfile'):
            assert string(a[-1])==ini and ini in profiles,string(a[-1])
            key = (string(a[0]),string(a[1]))
            settings.append(key)
            if n==4:
                assert key[1]!='LogFile'
                r=int(profiles[ini].get(key,a[2]))
            else:
                default=string(a[2]) if a[2] else ''
                if key[1]=='LogFile':assert key==('General','LogFile') and default==''
                assert a[4]>0
                value=profiles[ini].get(key,default).encode('ascii')[:a[4]-1]
                u.mem_write(a[3],value+b'\0')
                r=len(value)
        if name=='WritePrivateProfileStringA':
            values=tuple(string(x) for x in a)
            if values[:2]==('Video','Renderer'):
                assert displaying and values==('Video','Renderer','Glide',ini),values
            elif values[:2]==('Video','Width'):
                assert menu and values==('Video','Width','800',ini)
            else:assert values==('General','LogFile','0',ini),values
            writes.append(values)
            r=int(not readonly)
            if r:profiles[ini][values[:2]]=values[2]
        if name=='CreateFileA':
            assert enabled and not opened
            assert string(a[0])==logfile,string(a[0])
            assert a[1]&0x40000000 and a[4] in (2,4)
            if a[4]==2:output.clear()
            opened=True
            r=handle
        if name=='SetFilePointer':
            assert enabled and opened and a==(handle,0,0,2)
            r=len(output)
        if name=='WriteFile':
            assert enabled and opened and a[0]==handle
            output.extend(u.mem_read(a[1],a[2]))
            put(a[3],a[2])
        if name=='CloseHandle':
            assert enabled and opened and a[0]==handle
            opened=False
        if name=='PeekMessageA': r = 0
        if name=='MessageBoxA': errors.append(string(a[1]))
        if name=='ExitProcess':
            assert a[0]==1
            u.emu_stop()
        u.reg_write(AX,r)
    u.hook_add(UC_HOOK_CODE,api,begin=API,end=API+65535)
    def call(fn,*args):
        put(STACK,STOP,*args)
        u.reg_write(SP,STACK)
        try: u.emu_start(fn,STOP,count=2000000)
        except Exception:
            print('IP',hex(u.reg_read(IP)),'last calls',calls[-10:],errors)
            raise
        if calls[-1]!='ExitProcess':
            assert u.reg_read(IP)==STOP
            assert u.reg_read(SP)==STACK+4
    u.reg_write(SP,STACK)
    u.emu_start(entry,original,count=1000000)
    assert u.reg_read(IP)==original and u.reg_read(SP)==STACK,(calls[-10:], errors)
    assert settings.count(('Video','Renderer'))==1 and 'LoadLibraryA' not in calls and not errors
    assert 'GetFileAttributesA' in calls and calls.count('CopyFileA')==int(migrate)
    def check_log():
        assert settings.count(('General','LogFile'))==1,settings
        assert not (loaded or initialized or displaying or locked or allocated)
        assert calls.count('FreeLibrary')==(0 if missing=='driver' else loads)
        assert calls.count('_grGlideInit@0')==calls.count('_grGlideShutdown@0')
        expected=profile.copy()
        assert sum(w[0]=='General' for w in writes)==int(not log)
        if not log and not readonly:expected['General','LogFile']='0'
        if renderer is None:
            assert sum(w[1]=='Renderer' for w in writes)==int(not missing)
            if not missing and not readonly:expected['Video','Renderer']='Glide'
        if menu:expected['Video','Width']='800'
        assert profiles[ini]==expected
        if migrate:assert profiles[old]==profile
        assert not opened
        if enabled:
            assert 'CreateFileA' in calls and 'WriteFile' in calls
            assert output!=original_log and output
            if not missing:assert b'Renderer ready: Glide' in output
        else:
            assert output==original_log
            assert all(k not in calls for k in ('CreateFileA','SetFilePointer','WriteFile','CloseHandle'))
    exports={name:get(slot) for name,slot in slots.items()}
    assert all(any(base+lo<=pc<base+lo+n and flags&0x20000000
                   for lo,n,_,_,flags in exe.sec.values()) for pc in exports.values())
    call(exports['FxInit'],INSTANCE)
    if missing:
        assert len(errors)==1 and 'GLIDE2X.DLL' in errors[0] and calls[-1]=='ExitProcess',(missing,errors,calls[-10:])
        if missing=='driver' or missing in GLIDE:
            assert (not resolved if missing=='driver' else missing==resolved[-1])
            assert '_grGlideInit@0' not in calls
        else:
            assert '_grSstQueryHardware@4' in calls
            preflight=missing in ('lock','unlock','null','pitch','format','origin')
            assert windows==([7] if missing in ('open','texture') or preflight else [])
            assert calls.count('_grSstWinClose@0')==int(missing=='texture' or preflight)
            if preflight:assert '_grBufferSwap@4' not in calls
        check_log()
        return
    assert not errors and resolved==list(GLIDE)*2
    assert loads==2 and initialized and displaying and windows==[7]
    assert calls.count('_grLfbLock@24')==calls.count('_grLfbUnlock@8')==1
    assert calls.count('_grBufferSwap@4')==1
    assert calls.count('_grGlideInit@0')==2 and calls.count('FreeLibrary')==1
    assert calls.index('_grGlideShutdown@0')<calls.index('FreeLibrary')<calls.index('_grSstSelect@4')
    # Check the actual mode list exposed to the original F11 code.
    count={'97':0x5f3aa4,'69':0x5605e4,'61':0x5621ec}[year]
    nodes={'97':0x4bfc44,'69':0x5620bc,'61':0x563cc4}[year]
    assert get(count)==mode_count,(board,get(count))
    node=get(nodes)
    for width in (512,640,800,1024)[:mode_count]:
        assert get(node+4)==width
        node=get(node+16)
    assert not node
    call(exports['FxMovieClear'])
    assert calls[-1]=='_grBufferClear@12'
    call(exports['FxMovieEnd'])
    assert '_grBufferSwap@4' in calls and initialized and displaying
    if menu:
        call(exports['FxMode'],0xffffffff)
        page=get({'97':0x737034,'69':0x570bc4,'61':0x5727cc}[year])
        assert allocated and HEAP<=page<HEAP+0x200000
        row=pack('<640H',*range(640))
        u.mem_write(page,row*480)
        u.mem_write(LFB,b'\xad'*(PITCH*480))
        call(exports['FxMenu'])
        assert calls.count('_grLfbLock@24')==calls.count('_grLfbUnlock@8')==2
        assert u.mem_read(LFB,PITCH*480)==(row+b'\xad'*(PITCH-len(row)))*480
        # Reopen the card at gameplay resolution and again for the menu.
        call(exports['FxMode'],8)
        # Use two synthetic map tiles sharing one atlas entry. Replace
        # only the game's outer scene and HUD for a deterministic draw.
        # The linked GPU dispatch, palette conversion, projection and
        # direct HUD row bindings are still the production x86 code.
        symbols=mapping(int(year)) if year!='97' else {}
        def va(p):return symbols[p] if symbols else p
        for p in (0x6552b0,0x655074,0x5f3a8c):put(va(p),0)
        atlas,palette=HEAP+0x100000,HEAP+0x110000
        put(va(0x782a00),atlas)
        put(va(0x7829fc),palette)
        u.mem_write(atlas,b'\1'*65536)
        put(palette+256,0x07e0)
        code=bytearray()
        for left in (110,140):
            args=(0,1,left,left+30,left,left+30,70,100)
            for value in reversed(args):code+=b'\x68'+pack('<I',value)
            code+=b'\xb8'+pack('<I',exports['FxTopH'])+b'\xff\xd0\x83\xc4\x20'
        u.mem_write(va(0x428b40),bytes(code)+b'\xc3')
        rows={'97':0x5f3ac8,'69':0x560608,'61':0x562210}[year]
        u.mem_write(va(0x46dbb0),b'\xa1'+pack('<I',rows+28)+b'\x66\xc7\x40\x1a\x1f\xf8\xc3')
        call(exports['FxDraw'])
        call(exports['FxPresent'])
        assert u.mem_read(LFB+7*PITCH+26,2)==b'\x1f\xf8'
        assert len(uploads)==1 and bindings==uploads and len(triangles)==4
        assert {p for tri in triangles for p in tri}=={(x,y) for x in (110,140,170) for y in (70,100)}
        call(exports['FxMode'],0xffffffff)
        assert windows==[7,8,7] and initialized and displaying
    call(exports['FxShutdown'])
    call(exports['FxShutdown'])
    assert calls.count('_grSstWinClose@0')==len(windows)
    check_log()

if __name__=='__main__':
    for year in PROGRAM:
        for missing in [None,'driver',*GLIDE,'query','board','removed','open','texture',
                        'lock','unlock','null','pitch','format','origin']:
            run(year,missing)
        for value in ('0','1','','01','10','on'):
            run(year,log=value)
        run(year,readonly=True)
        run(year,migrate=True)
        run(year,migrate=True,log='1')
        run(year,renamed=True,log='1')
        run(year,missing='driver',log='1')
        for model in BOARDS:run(year,board=model)
        run(year,renderer=None,menu=True)
        run(year,renderer=None,missing='open')
        print(f'{PROGRAM[year]} passed 56 Glide cases covering probe, failure cleanup, '
              'mode filtering, menu pixels, display changes, settings and logs.')
