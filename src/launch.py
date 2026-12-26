"""Give the compact Windows game its own startup selector. No new PE imports."""
from struct import unpack_from,pack_into
from embed import assemble
NAMES = {97:'GTA',69:'GTAL69',61:'GTAL61'}
INIS = {year:stem+'.INI' for year,stem in NAMES.items()}
LEGACY = {97:'GTAWFX.INI',69:'GTA69FX.INI',61:'GTA61FX.INI'}

def code_from_coff(obj):
    assert obj[20:28]==b'.text\0\0\0' and unpack_from('<H',obj,52)[0]==0
    count,pos=unpack_from('<II',obj,36)
    b=obj[pos:pos+count]
    assert b[:7]==bytes.fromhex('9c60e800000000') and b[-5:]==b'\xe9\0\0\0\0'
    return b

def bind(year,exe,objects):
    """Keep .fxcode's original indirect calls. Resolve .fxdata slots once."""
    raw=bytearray(exe)
    def u32(p):return unpack_from('<I',raw,p)[0]
    def write(p,n): pack_into('<I',raw,p,n)
    def aligned(d):return d+bytes((-len(d))%512)
    pe=u32(60)
    o=pe+24
    assert raw[pe:pe+6]==b'PE\0\0L\x01' and u32(o+36)==512
    secs={}
    for i in range(unpack_from('<H',raw,pe+6)[0]):
        h=o+224+40*i
        secs[raw[h:h+8].rstrip(b'\0').decode('ascii')]=h
    def off(rva):
        for h in secs.values():
            diff=rva-u32(h+12)
            if 0<=diff<u32(h+16):return u32(h+20)+diff
        raise ValueError('Address not backed by file')
    def string(rva):
        at=off(rva)
        return raw[at:raw.index(0,at)].decode('ascii')
    cx,dx=secs['.fxcode'],secs['.fxdata']
    rx,rw=u32(cx+12),u32(dx+12)
    pos,dat=off(rx),off(rw)
    assert rw-rx==4096 and dat-pos==512 and len(raw)-dat==1536
    assert u32(o+104)==rw and u32(o+108)==200
    slots={}
    for a in range(dat,dat+160,20):
        mod=string(u32(a+12)).upper()
        if mod not in ('KERNEL32.DLL','USER32.DLL'):continue
        slot=u32(a+16)
        p=off(u32(a) or slot)
        while u32(p):
            if u32(p)<0x80000000:slots[string(u32(p)+2)]=slot
            slot+=4
            p+=4
    name=u32(dat+160+12)
    assert string(name)==f'GD3D{year}.DLL' and u32(dat+160+16)==rw+0x408
    raw[off(name):off(name)+10]=bytes(10)
    raw[dat+160:dat+200]=bytes(40)
    write(o+108,180)
    entry=u32(o+16)
    code=raw[pos:dat]+CODE
    pack_into('<i',code,len(code)-4,entry-rx-len(code))
    meta=raw[dat:]+bytes(0x600)
    apis=('GetModuleHandleA','GetModuleFileNameA','GetProcAddress','LoadLibraryA','ExitProcess','MessageBoxA')
    pack_into('<8I',meta,0x600,rw,entry,*(slots[k] for k in apis))
    values=(LEGACY[year], '', 'USER32.DLL', 'DDRAW.DLL',
            'KERNEL32.DLL','Video','Renderer','DirectDraw','Glide','Direct3D','D3D','3DFX','DD')
    strings={0x620+i*16:s for i,s in enumerate(values)}
    strings.update({
        0x700:'GetPrivateProfileStringA',0x720:'WritePrivateProfileStringA',0x740:'lstrcmpiA',
        0x750:'GetFileAttributesA',0x770:'CopyFileA',
        0x7d0:'General',0x7e0:'LogFile',0x7f0:'0',
        0x780:'Invalid Renderer under [Video]. Choose DirectDraw, Direct3D or Glide.',
        0x800:'Could not initialise the GTA renderer settings. Check the installation path.',
        0x880:'Could not start the selected renderer. Check the Windows driver and DirectX installation.'})
    for at,s in strings.items():
        b=s.encode('ascii')+b'\0'
        assert not any(meta[at:at+len(b)]) and at+len(b)<=min([x for x in strings if x>at]+[0x900])
        meta[at:at+len(b)]=b
    return assemble(raw,meta,objects,code,secs,slots,pe,o,cx,dx,rx,rw)

# Generated from select.s. The last rel32 jumps to the original entry.
CODE=bytes.fromhex("""
9c60e8000000005b81c3f90d0000fc89dd2bab000600008d8360060000508b8308060000ff540500
85c00f845303000089c68d830007000050568b8310060000ff54050085c00f843703000089830009
00008d832007000050568b8310060000ff54050085c00f84170300008983040900008d8340070000
50568b8310060000ff54050085c00f84f70200008983080900008d835007000050568b8310060000
ff54050085c00f84d702000089830c0900008d837007000050568b8310060000ff54050085c00f84
b702000089831009000068040100008d8340090000506a008b830c060000ff54050083f8050f8290
0200003d040100000f83850200008d8b400900008d7c01fc803f2e0f8572020000c7072e494e49c6
4704008d834009000050ff930c09000083f8ff755a8d8b4009000039cf0f8648020000807fff5c74
09807fff2f74034febe929cf81fff8000000773389ce89f981ec0401000089e7f3a48db320060000
b90c000000f3a489e76a018d83400900005057ff931009000081c404010000c783440a0000000000
008d8340090000506a208d8320090000508d83f0060000508d83e0070000508d83d007000050ff93
0009000085c075248d8340090000508d83f0070000508d83e0070000508d83d007000050ff930409
0000eb1383f801750e80bb20090000310f9483440a00008d8340090000506a208d8320090000508d
83f0060000508d8380060000508d837006000050ff930009000085c00f849f0000008d8390060000
508d832009000050ff930809000085c00f84950000008d83a0060000508d832009000050ff930809
000085c0746f8d83b0060000508d832009000050ff930809000085c0745e8d83c0060000508d8320
09000050ff930809000085c074468d83d0060000508d832009000050ff930809000085c074278d83
e0060000508d832009000050ff930809000085c0741d8db380070000e9c800000031c0eb13b80100
0000eb0cb802000000eb05b8040000008983480a00008b933006000001ea528d8360060000508b83
08060000ff5405008dbb000b0000e8560000008d8340060000508b8308060000ff5405008dbb800b
0000e83a0000005a8b3201ee8bbb3c06000001ef8b4a04f3a58b420801e88d72108dbb4009000057
6a0155ffd085c074328dbb08040000ad85c0745801e8abebf685c0742689c68b0785c0741501e850
568b8310060000ff54050085c0740cabebe5c38db300080000eb068db3800800006a108d83400900
0050566a008b831c060000ff5405006a018b8318060000ff540500cc619de900000000
""")
