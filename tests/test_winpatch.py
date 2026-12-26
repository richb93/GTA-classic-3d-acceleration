"""Exercise GTAPATCH.EXE under Unicorn. All file operations use an in-memory volume.

    python3 -B tests/test_winpatch.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE [GTAPATCH.EXE [OLD.EXE]]
"""
from pathlib import Path
from struct import pack, unpack
import ntpath
import sys

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_ESP
from pe import PE, u16, u32

ROOT = Path(__file__).resolve().parents[1]
API, CMD, STACK, HEAP = 0x3000000, 0x3001000, 0x3100000, 0x4000000
INVALID = 0xffffffff
CWD = r'C:\My Games\GTA\GTAWIN'
EXE = r'"C:\My Tools\GTAPATCH.EXE"'
ARGC = dict(GetCommandLineA=0, GetOpenFileNameA=1, CommDlgExtendedError=0,
            MessageBoxA=4, GetFullPathNameA=4, CreateFileA=7, GetFileSize=2,
            ReadFile=5, WriteFile=5, FlushFileBuffers=1, CloseHandle=1, SetFilePointer=4,
            DeleteFileA=1, MoveFileA=2, GetFileAttributesA=1,
            VirtualAlloc=4, VirtualFree=3, ExitProcess=1)


def canonical(name):
    return ntpath.normpath(ntpath.join(CWD,name)).upper()


def run(image, title, files, command='', selection=(), failure=None, expected=None, status=1):
    """Run the actual entry point, stubbing only the imported Win32 functions."""
    u = Uc(UC_ARCH_X86, UC_MODE_32)
    def put(p,value):
        u.mem_write(p,pack('<I',value))
    def get(p):
        return u32(u.mem_read(p,4),0)
    def string(p):
        data = bytearray()
        while len(data)<4096:
            b = u.mem_read(p+len(data),1)[0]
            if not b:
                return data.decode('latin1')
            data.append(b)
        raise AssertionError('Invalid ANSI string')
    def path(p):
        return canonical(string(p))
    stubs = {}
    u.mem_map(image.base,len(image.buf))
    u.mem_write(image.base,bytes(image.buf))
    u.mem_map(API,4096)
    for methods in image.imports.values():
        for name,rva in methods:
            stub = API+16*len(stubs)
            stubs[stub] = name
            put(image.base+rva,stub)
            u.mem_write(stub,b'\xc2'+pack('<H',4*ARGC[name]))
    u.mem_map(CMD,0x10000)
    u.mem_write(CMD,(EXE+' '+command).encode('latin1')+b'\0')
    u.mem_map(STACK,0x100000)
    u.reg_write(UC_X86_REG_ESP,STACK+0xfff00)
    originals = {canonical(k):v for k,v in files.items()}
    disk = dict(originals)
    outputs = {canonical(k):v for k,v in (expected or {}).items()}
    assert not originals.keys() & outputs.keys()
    live, blocks = {}, {}
    heap = HEAP
    dialogs, messages, exits, moves, faults = [], [], [], [], []
    def fail(kind):
        if failure == kind:
            faults.append(kind)
            return True
        return False
    def call(u,pc,size,ctx):
        nonlocal heap
        name = stubs[pc]
        n = ARGC[name]
        a = unpack('<%dI'%n,u.mem_read(u.reg_read(UC_X86_REG_ESP)+4,4*n)) if n else ()
        ret = 1
        if name=='ExitProcess':
            exits.append(a[0])
            u.emu_stop()
            return
        elif name=='GetCommandLineA':
            ret = CMD
        elif name=='MessageBoxA':
            messages.append(string(a[1]))
        elif name=='GetOpenFileNameA':
            p = a[0]
            dialogs.append(p)
            assert get(p)==76 and get(p+52)&0x80200==0x80200
            assert not command and len(dialogs)==1
            if not selection:
                ret = 0
            else:
                names = list(selection)
                if len(names)>1:
                    folder = ntpath.dirname(names[0])
                    assert all(ntpath.dirname(x)==folder for x in names)
                    names = [folder]+[ntpath.basename(x) for x in names]
                buf = ('\0'.join(names)+'\0\0').encode('latin1')
                assert len(buf)<=get(p+32)
                u.mem_write(get(p+28),buf)
                offset = len(names[0])+1 if len(names)>1 else names[0].rfind('\\')+1
                ext = 0 if len(names)>1 else names[0].rfind('.')+1
                u.mem_write(p+56,pack('<HH',offset,ext))
        elif name=='CommDlgExtendedError':
            ret = 0x3003 if fail('dialog') else 0
        elif name=='GetFullPathNameA':
            text = ntpath.normpath(ntpath.join(CWD,string(a[0]))).encode('latin1')
            if len(text)>=a[1]:
                ret = len(text)+1
            else:
                ret = len(text)
                u.mem_write(a[2],text+b'\0')
                if a[3]:
                    put(a[3],a[2]+text.rfind(b'\\')+1)
        elif name=='VirtualAlloc':
            assert not a[0] and a[1] and a[2]&0x1000 and a[3]==4
            if fail('memory'):
                ret = 0
            else:
                ret = heap
                blocks[ret] = (a[1]+4095)&~4095
                u.mem_map(ret,blocks[ret])
                heap += blocks[ret]+4096
        elif name=='VirtualFree':
            assert a[1:]==(0,0x8000)
            u.mem_unmap(a[0],blocks.pop(a[0]))
        elif name=='GetFileAttributesA':
            ret = 0x20 if path(a[0]) in disk else INVALID
        elif name=='CreateFileA':
            key = path(a[0])
            write = bool(a[1]&0x40000000)
            if write:
                assert a[4]==1, 'Only CREATE_NEW may write'
                if key in disk or fail('readonly'):
                    ret = INVALID
                else:
                    disk[key] = b''
            else:
                assert a[1]&0x80000000 and a[4]==3
                if key not in disk:
                    ret = INVALID
            if ret!=INVALID:
                ret = 100
                while ret in live:
                    ret += 1
                live[ret] = [key,0,write]
        elif name=='GetFileSize':
            ret = len(disk[live[a[0]][0]])
            if a[1]:
                put(a[1],0)
        elif name=='SetFilePointer':
            assert a[1:]==(0,0,0)
            if fail('seek'):
                ret = INVALID
            else:
                live[a[0]][1] = 0
                ret = 0
        elif name=='ReadFile':
            key,pos,_ = live[a[0]]
            assert not a[4]
            chunk = disk[key][pos:pos+a[2]]
            if key in originals and fail('read'):
                chunk = b''
                ret = 0
            elif key not in originals and chunk and fail('corrupt'):
                chunk = bytes([chunk[0]^1])+chunk[1:]
            if chunk:
                u.mem_write(a[1],chunk)
            put(a[3],len(chunk))
            live[a[0]][1] += len(chunk)
        elif name=='WriteFile':
            key,pos,write = live[a[0]]
            assert write and key not in originals and not a[4] and pos==len(disk[key])
            data = bytes(u.mem_read(a[1],a[2]))
            if fail('write'):
                data = data[:3]
                ret = 0
            disk[key] += data
            live[a[0]][1] += len(data)
            put(a[3],len(data))
        elif name=='FlushFileBuffers':
            assert live[a[0]][2]
            ret = int(not fail('flush'))
        elif name=='CloseHandle':
            del live[a[0]]
        elif name=='DeleteFileA':
            key = path(a[0])
            assert key not in originals and all(v[0]!=key for v in live.values())
            ret = int(disk.pop(key,None) is not None)
        elif name=='MoveFileA':
            src,dst = map(path,a)
            assert src not in originals and all(v[0]!=src for v in live.values())
            assert ntpath.dirname(src)==ntpath.dirname(dst)
            if src not in disk or dst in disk or fail('move'):
                ret = 0
            else:
                assert dst in outputs and disk[src]==outputs[dst], (title,dst)
                disk[dst] = disk.pop(src)
                moves.append(dst)
        else:
            raise AssertionError(name)
        u.reg_write(UC_X86_REG_EAX,ret)
    u.hook_add(UC_HOOK_CODE,call,begin=API,end=API+4095)
    u.emu_start(image.base+u32(image.data,image.opt+16),0,timeout=90_000_000)
    assert exits==[status], (title,exits,messages)
    assert bool(dialogs)==(not command)
    assert not live and not blocks,(title,live,blocks)
    assert failure is None or faults,(title,failure)
    assert set(moves)==set(outputs) and disk=={**originals,**outputs}, (title,list(disk),messages)
    if '/quiet' in command or (not command and not selection and not failure):
        assert not messages
    else:
        assert len(messages)==1 and messages[0]
    print('PASS',title,flush=True)


def main(gta,l69,l61,patcher=ROOT/'GTAPATCH.EXE',legacy=None):
    image = PE(Path(patcher))
    assert not image.is_dll
    assert set(image.imports)=={'KERNEL32.DLL','USER32.DLL','COMDLG32.DLL'}
    assert tuple(u16(image.data,image.opt+i) for i in (40,42,48,50,68))==(4,0,4,0,2)
    assert not any(flags&0xa0000000==0xa0000000 for *_,flags in image.sec.values())
    # Drag/drop may supply absolute paths from outside the working folder.
    folder = r'D:\Retro Games\Grand Theft Auto\GTAWIN'
    names = [folder+'\\'+s for s in ('GRAND THEFT AUTO.EXE','GTA_UK.EXE','GTA_61.EXE')]
    src = dict(zip(names,[Path(p).read_bytes() for p in (gta,l69,l61)]))
    dest = {ntpath.join(folder,s):(ROOT/'gtawin'/s).read_bytes() for s in ('GTA.EXE','GTAL69.EXE','GTAL61.EXE')}
    first = src[names[0]]
    one = {names[0]:first}
    output = ntpath.join(folder,'GTA.EXE')
    gta_out = {output:dest[output]}
    quoted = '"'+names[0]+'"'
    run(image,'quoted drag/drop batch',src,' '.join('"'+p+'"' for p in names[::-1]),expected=dest,status=0)
    run(image,'single file picker',one,selection=names[:1],expected=gta_out,status=0)
    run(image,'multi-select picker',src,selection=names[1:],expected={k:v for k,v in dest.items() if k!=output},status=0)
    run(image,'relative quiet CLI',{'RETAIL.EXE':first},'/quiet RETAIL.EXE',expected={'GTA.EXE':dest[output]},status=0)
    run(image,'cancel picker',one,status=2)
    run(image,'picker error',one,failure='dialog',status=2)
    run(image,'help',one,'/?',status=0)
    run(image,'quiet without filenames',one,'/quiet',status=2)
    run(image,'too many arguments',one,quoted+' A.EXE B.EXE C.EXE',status=2)
    run(image,'unclosed quotation mark',one,quoted[:-1],status=2)
    run(image,'oversize argument',one,'/quiet '+('X'*260),status=2)
    run(image,'missing file',{},quoted)
    run(image,'truncated source',{names[0]:first[:-1]},quoted)
    run(image,'same-size unknown source',{names[0]:first[:-1]+bytes([first[-1]^1])},'/quiet '+quoted)
    run(image,'existing destination',{**one,output.lower():b'KEEP ME'},quoted)
    run(image,'existing temp file',{**one,ntpath.join(folder,'GTA.TMP'):b'KEEP ME'},quoted)
    run(image,'input already has output name',{'GTA.EXE':first},'GTA.EXE')
    run(image,'mixed batch',one,'/quiet MISSING.EXE '+quoted,expected=gta_out)
    for error in ('read','memory','readonly','write','flush','seek','corrupt','move'):
        run(image,error,one,quoted,failure=error)
    if legacy:
        old = Path(legacy).read_bytes()
        assert len(first)==len(old) and first!=old
        run(image,'rejected earlier pre-patched GTA',{names[0]:old},quoted)


if __name__=='__main__':
    if not __debug__ or len(sys.argv) not in (4,5,6):
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
