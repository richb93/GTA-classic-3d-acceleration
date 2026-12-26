"""Build two standalone London adapters from shared GTA sources and verified London EXEs."""
import hashlib,re,struct
from pathlib import Path
import video,world,audio,menu
HERE=Path(__file__).resolve().parent
BASE=HERE/'base'
modules=(world,audio,menu,video)
HASH={69:'1fa3934f330b0097a0cb8160e3968d78e93cb4a808703ad4854bdb1f87bae39a',
      61:'549020e49aad17d1ef26bc5766a8374503c5a5936251b793bf8be2a1d90700c5'}
def merge(key,year):
    out={}
    for module in modules:
        for a,b in getattr(module,key)(year).items():
            if a in out and out[a]!=b: raise ValueError(f'Conflicting bindings {a}')
            out[a]=b
    return out
def translate(year,folder):
    bindings=merge('mapping',year)
    def sub(m):
        old=int(m[0],16)
        if old in bindings:return hex(bindings[old])
        if old==0x400000 or old in bindings.values() or old in (0x858914,0x859914):return m[0]
        raise ValueError(f'Unmapped constant {m[0]} in {file.name}')
    for file in sorted(BASE.iterdir()):
        if file.suffix not in ('.c','.h','.inc'):continue
        s=file.read_text()
        for module in modules:s=module.adapt(year,file.name,s)
        # DirectX backends have no embedded game addresses. In particular
        # an HRESULT or packed pixel constant must never be remapped.
        if file.name not in ('dxdevice.inc','draw3d.inc'):
            s=re.sub(r'0x[4-8][0-9a-fA-F]{5}(?![0-9a-fA-F])',sub,s)
        (folder/file.name).write_text(s)
    return bindings

def check(ok,reason):
    if not ok:raise ValueError(reason)
def patch(year,raw):
    CALLS=merge('calls',year)
    DISPLAY_CODE,DISPLAY_DATA=video.retired(year)
    WIN_SHA=HASH[year]
    check(hashlib.sha256(raw).hexdigest() == WIN_SHA, 'Unrecognised London EXE. Please check the build and file order.')
    exe=bytearray(raw)
    def u32(off): return struct.unpack_from('<I',exe,off)[0]
    def u16(off): return struct.unpack_from('<H',exe,off)[0]
    def put(offset,*numbers): struct.pack_into('<%dI'%len(numbers),exe,offset,*numbers)
    pe=u32(60)
    opt=pe+24
    sec=opt+u16(pe+20)
    n=u16(pe+6)
    ib=u32(opt+28)
    check(u16(opt)==0x10b and ib==0x400000 and n==5 and u32(opt+32)==4096 and u32(opt+36)==512 and len(raw)%512==0,'Unexpected PE')
    check(sec+40*(n+2)<=u32(opt+60) and not any(raw[sec+40*n:sec+40*(n+2)]),'No free section headers')
    def off(rva):
        for s in range(sec,sec+40*n,40):
            if 0<=rva-u32(s+12)<u32(s+16):
                return u32(s+20)+rva-u32(s+12)
        raise ValueError('Invalid input RVA')
    imp=off(u32(opt+104))
    end=imp
    while any(exe[end:end+20]): end+=20
    # Two extra sections. Loader edits the data IAT. Code stays read-only.
    rx=u32(opt+56)
    rw=rx+4096
    # Add the companion descriptor and a null terminator. The Direct3D
    # driver is owned by the DLL. The game imports only the companion.
    # Place the import names in the space before the original companion
    # address table. Its position must remain stable for the audio hooks
    # and to keep every existing code section byte-identical to M12.
    iat=0x408
    check(end-imp==160,'Unsupported native import layout')
    data=bytearray(exe[imp:end])+bytearray(40)
    def append(content):
        pos=len(data)
        data.extend(content)
        data.extend(bytes(-len(data)%4))
        return pos
    dll=f'GD3D{year}.DLL'
    names=list(CALLS)+audio.NAMES
    lib=append(dll.encode('ascii')+b'\0')
    pointers=[rw+append(b'\0\0'+name.encode('ascii')+b'\0') for name in names]
    table=struct.pack('<%dI'%(len(names)+1),*pointers,0)
    check(len(data)<=iat,'Import names overlap the address table')
    data.extend(bytes(iat-len(data)))
    append(table)
    ilt=append(table)
    struct.pack_into('<5I',data,end-imp,rw+ilt,0,0,rw+lib,rw+iat)
    code=bytearray()
    seen=set()
    for i,(name,(target,sites)) in enumerate(CALLS.items()):
        stub=rx+len(code)
        # call next / pop eax / jmp [eax + IAT displacement], no base relocations.
        code.extend(b'\xe8\0\0\0\0\x58\xff\xa0'+struct.pack('<i',rw+iat+4*i-stub-5))
        for site in sites:
            at=off(site-ib)
            check(site not in seen and raw[at]==(0xe9 if name=='FxMenu' else 0xe8) and site+5+struct.unpack_from('<i',raw,at+1)[0]==target, f'Unexpected call at {site:08x}')
            seen.add(site)
            struct.pack_into('<i',exe,at+1,ib+stub-site-5)
    # The Map and UI helpers do not use the software display backend.
    # Remove the static MGL implementation, the old display/input wrappers
    # and their private tables without moving unrelated code or game data.
    # Retain original copyright notices. Skip retired fixups by changing them
    # to IMAGE_REL_BASED_ABSOLUTE padding, leaving block sizes unchanged.
    def retired(va):
        return any(lo<=va<hi for lo,hi in DISPLAY_CODE+(DISPLAY_DATA,))
    pos=off(u32(opt+136))
    limit=pos+u32(opt+140)
    relocated=[]
    removed=0
    while pos<limit:
        page,length=u32(pos),u32(pos+4)
        check(8<=length<=limit-pos and length%4==0,'Malformed relocation block')
        for r in range(pos+8,pos+length,2):
            f=u16(r)
            if not (f>>12): continue
            check(f>>12==3, 'Unexpected fixup type')
            va=page+ib+(f&4095)
            if retired(va):
                check(retired(va+3), 'Split display fixup')
                struct.pack_into('<H',exe,r,0)
                removed+=1
            else:
                relocated.append(va)
                check(not retired(u32(off(va-ib))),f'Live display pointer at {va:x}')
        pos+=length
    check(removed==3779,'Unexpected retired fixup count')
    for lo,hi in DISPLAY_CODE:
        a,b=off(lo-ib),off(hi-ib)
        check(b-a==hi-lo,'Discontinuous code interval')
        exe[a:b]=b'\xcc'*(b-a)
    a,b=(off(va-ib) for va in DISPLAY_DATA)
    exe[a:b]=bytes(b-a)
    for m in re.finditer(rb'Copyright [^\0]+',raw[a:b]):
        exe[a+m.start():a+m.end()]=m[0]
    # The original EXE exports only 23 glWindowPos*MESA methods in MGL.
    # Drop this directory after checking every exported RVA is retired.
    exp=off(u32(opt+96))
    size=u32(opt+100)
    check(size==0x4aa and u32(exp+20)==23,'Unexpected export layout')
    eat=off(u32(exp+28))
    check(all(retired(ib+u32(eat+i*4)) for i in range(23)),'Live export found')
    exe[exp:exp+size]=bytes(size)
    put(opt+96,0,0)
    def section(index,name,rva,content,flags):
        length=(len(content)+511)&~511
        check(length<=4096,'Section overflow')
        struct.pack_into('<8sIIIIIIHHI',exe,sec+40*index,name,len(content),rva,length,len(exe),0,0,0,0,flags)
        exe.extend(content)
        exe.extend(bytes(length-len(content)))
        return length
    menu.apply(year,exe,off)
    audio.apply(year,exe,off,ib+rw+iat+4*len(CALLS),relocated)
    csize=section(n,b'.fxcode',rx,code,0x60000020)
    dsize=section(n+1,b'.fxdata',rw,data,0xc0000040)
    struct.pack_into('<H',exe,pe+6,n+2)
    put(opt+4,u32(opt+4)+csize,u32(opt+8)+dsize)
    put(opt+56,rw+4096)
    put(opt+104,rw,end-imp+40)
    # Old and new IATs are not contiguous. Win9x loads these from the import descriptors.
    put(opt+96+8*12,0,0)
    if year==61:
        # Keep the native sprite fixup routine. Suppress the diagnostic file
        # calls and its scratch arrays. The arguments and relocated operands
        # stay intact. Only 24 bytes of local storage remain in use.
        def edit(a,b,c):
            pos=off(a-ib)
            old,new=bytes.fromhex(b),bytes.fromhex(c)
            check(len(old)==len(new) and exe[pos:pos+len(old)]==old,hex(a))
            exe[pos:pos+len(old)]=new
        edit(0x4a6150,'b8 e8 2e 00 00','b8 18 00 00 00')
        edit(0x4a6168,'e8 03 bf 02 00','31 c0 90 90 90')
        for a,old,new in [(0x4a6172,0x2f08,0x38),(0x4a6188,0x2efc,0x2c),
                          (0x4a61e7,0x2f00,0x30),(0x4a6239,0x2ee8,0x18)]:
            edit(a,struct.pack('<I',old).hex(),struct.pack('<I',new).hex())
        edit(0x4a619d,'3d 00 00 0c 00','eb 18 90 90 90')
        edit(0x4a61f7,'85 ff','eb 3a')
    print(f'London 19{year}, {len(seen)} redirected calls, {len(CALLS)+len(audio.NAMES)} DLL imports, {len(data)} bytes in import block')
    return bytes(exe)
