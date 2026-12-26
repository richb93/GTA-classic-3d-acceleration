"""Offline, exact-build patcher for the supplied 1997 Win32 release. Python 3.9+."""
import hashlib
import re
import struct
import music_menu, music_patch
WIN_SHA = 'd8716e7fe00bd0f64e353bfff76343753380c4d67105b209abee7170686225c1'
# (original target, call sites). All addresses use the PE's preferred base.
CALLS = {
    'FxGameKey': (0x46d460,[0x42f088]),
    'FxBlock': (0x427aa0,[0x428c13,0x428c6a,0x428cdd,0x428d34,0x428da8,0x428df7,0x428e63,0x428eb2]),
    'FxActor': (0x4357f0,[0x43571c,0x4357b6]),
    'FxInit': (0x4300b0,[0x4271a1]),
    'FxShutdown': (0x4307d0,[0x42749d]),
    'FxFatal': (0x49b370,[0x40127f]),
    'FxFlush': (0x42f7d0,[0x40cbe4,0x42724d,0x4272b2,0x436464]),
    'FxKey': (0x42f7e0,[0x4272c6,0x436606,0x4366cf,0x43684d,0x4368ef]),
    'FxMenu': (0x42f890,[0x4889a0]),
    'FxMovieFrame': (0x42f7e0,[0x40cd19]),
    'FxPalette': (0x42fab0,[0x40cc82,0x40cd70]),
    'FxMovieRect': (0x49be80,[0x40cceb]),
    'FxMovieClear': (0x49c350,[0x40cd41]),
    'FxMovieEnd': (0x49bc00,[0x40cd67]),
    'FxLoadMode': (0x42f9f0,[0x40bad1]),
    'FxPicker': (0x46c9a0,[0x42f4bc]),
    'FxSavedMode': (0x42faa0,[0x4077e1]),
    'FxDraw': (0x42efe0,[0x45d057]),
    'FxPresent': (0x42f040,[0x45cfce]),
    'FxFinish': (0x42f890,[0x45d0c7]),
    'FxMode': (0x42fb20,[0x42fa54,0x4889be,0x40cc23]),
    'FxLayer': (0x42b630,[0x428ba4]),
    'FxH': (0x4a72f5,[0x4291b0,0x429285,0x4296c5,0x429715,0x429d6a,0x42a537]),
    'FxV': (0x4a75f2,[0x429011,0x4290df,0x429563,0x4295b3,0x42a834,0x42af94]),
    'FxTopH': (0x4a72f5,[0x42931a,0x429468,0x429f08,0x42a6da]),
    'FxTopV': (0x4a75f2,[0x42ae3e,0x42b61e]),
    'FxSlope': (0x4a79d0,[0x429a5e,0x429c5a,0x42a1c2,0x42a423,0x42aa69,0x42aca0,0x42b206,0x42b47b]),
    'FxSprite': (0x4a7b3c,[0x4356c9,0x436022]),
    'FxSpriteAlt': (0x4a7c89,[0x435686,0x435fdb])
}

CALLS.update(music_menu.CALLS)
CALLS['FxProbe']=(0x471e80,[0x42725c])
CALLS['FxEndAudio']=(0x420910,[0x458d15])
CALLS['FxFindSessions']=(0x466770,[0x4084c6])
CALLS['FxCreateSession']=(0x466900,[0x4087e9])
CALLS['FxNotice']=(0x4b4f00,[0x4b30b4])

# Half-open preferred addresses for this release only. The game still owns
# its mode record helpers at 42F9A0 and the DPLAYX thunks at 4A6FA4.
DISPLAY_CODE = ((0x42f040,0x42f064), (0x42f7d0,0x42f99e),
                (0x42fab0,0x430750), (0x430780,0x430871),
                (0x499fc0,0x4a6fa4))
DISPLAY_DATA = (0x4c2f58,0x4c77f0)

def check(ok, reason):
    if not ok:
        raise ValueError(reason)

def patch(raw):
    check(hashlib.sha256(raw).hexdigest() == WIN_SHA,
          'Unsupported 1997 GTA Windows executable. Use the untouched retail file.')
    exe=bytearray(raw)
    def u32(off): return struct.unpack_from('<I',exe,off)[0]
    def u16(off): return struct.unpack_from('<H',exe,off)[0]
    def put(offset,*numbers): struct.pack_into('<%dI'%len(numbers),exe,offset,*numbers)
    pe=u32(60)
    opt=pe+24
    sec=opt+u16(pe+20)
    n=u16(pe+6)
    ib=u32(opt+28)
    check(u16(opt)==0x10b and ib==0x400000 and n==6 and u32(opt+32)==4096 and u32(opt+36)==512 and len(raw)%512==0,'Unexpected PE')
    check(sec+40*(n+2)<=u32(opt+60) and not any(raw[sec+40*n:sec+40*(n+2)]),'No free section headers')
    def off(rva):
        for s in range(sec,sec+40*n,40):
            if 0<=rva-u32(s+12)<u32(s+16):
                return u32(s+20)+rva-u32(s+12)
        raise ValueError('Invalid input RVA')
    # The retail menu has a built-in path for installs without a disc
    # requirement. Keep both the duration predicate and CD audio intact.
    flag = off(0x4bfae0-ib)
    site = off(0x40738d-ib)
    check(u32(flag)==1 and raw[site:site+9]==bytes.fromhex('a1 e0 fa 4b 00 85 c0 74 0f'),
          'Unexpected GTA menu disc setting')
    put(flag,0)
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
    dll='GD3D97.DLL'
    names=list(CALLS)+music_patch.NAMES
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
            check(site not in seen and raw[at]==(0xe9 if site==0x4889a0 else 0xe8) and site+5+struct.unpack_from('<i',raw,at+1)[0]==target, f'Unexpected call at {site:08x}')
            seen.add(site)
            struct.pack_into('<i',exe,at+1,ib+stub-site-5)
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
    check(removed==2017, 'Unexpected display fixup count')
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
    check(size==0x31a and u32(exp+20)==23,'Unexpected export layout')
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
    music_menu.apply(exe,off)
    music_patch.apply(exe,off,ib+rw+iat+4*len(CALLS),relocated)
    csize=section(n,b'.fxcode',rx,code,0x60000020)
    dsize=section(n+1,b'.fxdata',rw,data,0xc0000040)
    struct.pack_into('<H',exe,pe+6,n+2)
    put(opt+4,u32(opt+4)+csize,u32(opt+8)+dsize)
    put(opt+56,rw+4096)
    put(opt+104,rw,end-imp+40)
    # Old and new IATs are not contiguous. Win9x loads these from the import descriptors.
    put(opt+96+8*12,0,0)
    return bytes(exe)
