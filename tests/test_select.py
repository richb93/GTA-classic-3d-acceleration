"""Execute the retail-image entry stubs with Win32 API mocks under Unicorn."""
from pathlib import Path
from struct import pack,unpack
import sys
from unicorn import Uc,UC_ARCH_X86,UC_MODE_32,UC_HOOK_CODE
from unicorn.x86_const import *
from pe import PE,u32,u16

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from launch import INIS,NAMES,LEGACY
API,STACK=0x3100000,0x3200000
COUNT={'GetModuleHandleA':1,'GetProcAddress':2,'GetModuleFileNameA':3,'LoadLibraryA':1,
       'ExitProcess':1,'MessageBoxA':4,'GetPrivateProfileStringA':6,
       'WritePrivateProfileStringA':4,'lstrcmpiA':2,'GetFileAttributesA':1,'CopyFileA':3}
STUB={s:API+i*16 for i,s in enumerate(COUNT)}
DIR='C:\\Games and Stuff\\GTA\\GTAWIN\\'

def run(y,exe,setting,expect,relocate,fail=None,flag=None,mode="current",rename=None,directory=DIR):
    delta=0x1000000 if relocate else 0
    base=exe.base+delta
    rw=exe.sec['.fxdata'][0]
    entry=u32(exe.data,exe.opt+16)
    stock=u32(exe.buf,rw+0x604)
    assert stock<entry and entry==exe.sec['.fxcode'][0]+512
    u=Uc(UC_ARCH_X86,UC_MODE_32)
    u.mem_map(base,len(exe.buf))
    u.mem_write(base,bytes(exe.relocated(delta)))
    u.mem_map(STACK,65536)
    u.mem_map(API,4096)
    for k,v in STUB.items():u.mem_write(v,b'\xc2'+pack('<H',4*COUNT[k]))
    for dll,rows in exe.imports.items():
        for name,off in rows:
            if name in STUB:u.mem_write(base+off,pack('<I',STUB[name]))
    def string(addr):
        data=bytes(u.mem_read(addr,300))
        return data[:data.index(0)].decode('ascii')
    path=directory+(rename+'.INI' if rename else INIS[y])
    settingpath=directory+(rename or NAMES[y])+'.EXE'
    original=directory+LEGACY[y]
    ofile={('Video','FrameRate'):'60',('Music','CDQuality'):'0',('Video','Width'):'800'}
    if setting is not None:ofile['Video','Renderer']=setting
    if flag is not None:ofile['General','LogFile']=flag
    store={original:dict(ofile)}
    if mode=='current':
        store[path]=dict(ofile)
        store[original]['Video','Renderer']='DO NOT OVERWRITE'
    if mode=='fresh':store.clear()
    oldcopy=store.get(original,{}).copy()
    copies=[]
    loads=[];settings=[];messages=[];exits=[];resolved=[]
    def api(uc,ip,size,ctx):
        name=next(k for k,v in STUB.items() if v==ip)
        n=COUNT[name]
        a=unpack('<'+'I'*n,uc.mem_read(uc.reg_read(UC_X86_REG_ESP)+4,n*4))
        v=1
        if name=='GetModuleHandleA':
            v={'KERNEL32.DLL':0x4000000,'USER32.DLL':0x4001000}[string(a[0]).upper()] if a[0] else base
        elif name=='GetProcAddress':
            sym=string(a[1])
            if a[0] in (0x4000000,0x4001000):
                v=STUB.get(sym,0x6000000)
            else:
                assert a[0]==0x5000000 and sym in ('DirectDrawCreate','DirectDrawEnumerateA')
                resolved.append(sym)
                v=0 if fail=='symbol' else 0x6100000+len(resolved)*32
        elif name=='GetModuleFileNameA':
            assert not a[0] and a[2]==260
            uc.mem_write(a[1],settingpath.encode()+b'\0')
            v=260 if fail=='path' else len(settingpath)
        elif name=='GetFileAttributesA':
            assert string(a[0])==path
            v=0x20 if path in store else 0xffffffff
        elif name=='CopyFileA':
            assert (string(a[0]),string(a[1]),a[2])==(original,path,1)
            assert path not in store
            copies.append(original)
            v=int(original in store and fail!='readonly')
            if v:store[path]=store[original].copy()
        elif name=='GetPrivateProfileStringA':
            key=tuple(string(x) for x in a[:2])
            assert key in [('General','LogFile'),('Video','Renderer')] and not string(a[2])
            assert string(a[5])==path
            data=store.get(path,{}).get(key,'').encode()[:a[4]-1]
            uc.mem_write(a[3],data+b'\0')
            v=len(data)
        elif name=='WritePrivateProfileStringA':
            settings.append(tuple(map(string,a)))
            v=int(fail!='readonly')
            if v:store.setdefault(path,{})[settings[-1][:2]]=settings[-1][2]
        elif name=='lstrcmpiA':
            v=int(string(a[0]).lower()!=string(a[1]).lower())
        elif name=='LoadLibraryA':
            loads.append(string(a[0]))
            v=0 if fail=='library' else 0x5000000
        elif name=='MessageBoxA':messages.append((string(a[1]),string(a[2])))
        elif name=='ExitProcess':
            exits.append(a[0])
            uc.emu_stop()
        else:raise AssertionError(name)
        uc.reg_write(UC_X86_REG_EAX,v)
    u.hook_add(UC_HOOK_CODE,api,begin=API,end=API+4095)
    regs=[UC_X86_REG_EAX,UC_X86_REG_EBX,UC_X86_REG_ECX,UC_X86_REG_EDX,UC_X86_REG_EDI,
          UC_X86_REG_ESI,UC_X86_REG_EBP,UC_X86_REG_ESP,UC_X86_REG_EFLAGS]
    for i,k in enumerate(regs):u.reg_write(k,0x1450011*i+0x123)
    u.reg_write(UC_X86_REG_ESP,STACK+32768)
    u.reg_write(UC_X86_REG_EFLAGS,0x246)
    before=[u.reg_read(k) for k in regs]
    u.emu_start(base+entry,base+stock,count=10000)
    expected=[]
    if fail!='path':
        if not flag:expected.append(('General','LogFile','0',path))
        assert u32(bytes(u.mem_read(base+rw+0xa44,4)),0)==int(flag=='1')
        if mode!='fresh' and fail!='readonly':
            for k in [('Music','CDQuality'),('Video','Width'),('Video','FrameRate')]:
                assert store[path][k]==ofile[k]
    assert settings==expected,(settings,expected)
    assert store.get(original,{})==oldcopy
    assert copies==([original] if fail!='path' and mode!='current' and len(directory)<=248 else [])
    assert not loads and not resolved
    if expect is None or fail=='path':
        assert len(messages)==1 and exits==[1] and u.reg_read(UC_X86_REG_EIP)!=base+stock
        return
    assert not messages and not exits and u.reg_read(UC_X86_REG_EIP)==base+stock
    assert before==[u.reg_read(k) for k in regs]
    assert u32(bytes(u.mem_read(base+rw+0xa48,4)),0)==expect
    n=50 if y==97 else 53
    desc=u32(exe.buf,rw+0x630)
    assert u32(exe.buf,rw+0x634)==u32(exe.buf,rw+0x638)==0
    hooks=[u32(exe.buf,desc+16+4*i) for i in range(n)]
    text,count,*_=exe.sec['.video']
    assert all(text<=addr<text+count for addr in hooks)
    table=bytes(u.mem_read(base+rw+0x408,4*(n+1)))
    assert table==b''.join(pack('<I',base+addr) for addr in hooks)+bytes(4)
    assert u32(exe.buf,rw+0x63c)==exe.sec['.vstate'][0]
    assert bytes(u.mem_read(base+rw+0x940,len(path)+1))==path.encode()+b'\0'

def main():
    n=0
    for y,name in NAMES.items():
        folder=ROOT/'gtawin'
        e=PE(folder/(name+'.EXE'))
        assert set(e.imports)==set('MSS32.DLL SMACKW32.DLL DPLAYX.DLL KERNEL32.DLL USER32.DLL GDI32.DLL ADVAPI32.DLL WINMM.DLL'.split())
        assert e.dirs[1][1]==180
        assert not any((flags & 0xa0000000)==0xa0000000 for *_,flags in e.sec.values())
        assert e.sec['.vstate'][2]==0 and e.sec['.video'][4]==0x60000020
        assert all((prefix+str(y)+'.DLL').encode() not in e.data for prefix in ('GDDW','GD3D','GGLD'))
        assert b'RENDERER.INI' not in e.data.upper() and b'GLIDE2X.DLL' in e.data
        for moved in (False,True):
            for key,preferred,err in [
                (None,0,None),('',0,None),(None,0,'readonly'),
                ('DirectDraw',4,None),('dd',4,None),('Direct3D',2,None),
                ('d3d',2,None),('GLiDe',1,None),('3dfx',1,None),
                ('Frob',None,None),('DirectDraw'*10,None,None),('glide',1,'readonly'),
                ('dd',4,'readonly'),('DirectDraw',4,'path')]:
                run(y,e,key,preferred,moved,err)
                n+=1
            for case in [
                (None,0,None,None,'fresh',None,DIR),
                (None,0,'readonly',None,'fresh',None,DIR),
                ('Direct3D',2,None,None,'legacy',None,DIR),
                ('Glide',1,None,'1','legacy',None,DIR),
                ('Glide',1,None,'0','current','My GTA.release',DIR),
                ('DD',4,None,'on','current',None,DIR),
                ('D3D',2,None,'10','current',None,DIR),
                ('3dfx',1,None,'01','current',None,DIR),
                ('DirectDraw',4,None,'','current',None,DIR),
                ('DirectDraw',4,None,'1','current',None,DIR),
                (None,0,None,None,'fresh','x','C:'+chr(92)+'z'*250+chr(92))]:
                run(y,e,case[0],case[1],moved,*case[2:])
                n+=1
    print(n,'startup scenarios passed, including relocation and failure paths')
if __name__=='__main__':main()
