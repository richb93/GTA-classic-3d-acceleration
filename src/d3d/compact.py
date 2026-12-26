"""Compact verified in-memory images before installing the M14 entry stub."""
from hashlib import sha256
import struct

# Name, SHA256, delta of the software rasteriser from the 1997 build.
INPUTS = {
    97: ('GTA_D3D.EXE', '9f98cc88f8b09693bb231521658e9a0d781612d1fe40dbc9eb66ed2270911953', 0),
    69: ('GTAL69_D3D.EXE','8c779b750df41ea3ec5fde2c07c2752458a163b67b2291a8aa1dfd40b555033b', 0xddb0),
    61: ('GTAL61_D3D.EXE','a0d081cb9b85003018b464ac3b963f8d65873f24cb6700d12601d5f7392c38e3', 0xead0),
}
# Original rasteriser spans, half-open. Keep all five and their 1,526
# relocations for DirectDraw. Remove only actual padding and retired code.
RASTER = ((0x4a6fb0,0x4a7dd6), (0x4a80bc,0x4a832a),
          (0x4a8800,0x4aa35e), (0x4aaa4c,0x4ab4ff), (0x4ab5e8,0x4abea0))

# Virtual-only suffixes. Backed data ends on a file alignment boundary.
# The following section always starts on a full 4 KiB RVA boundary.
# Preserve the original section permissions and the original header size at this stage.
TEXT = {
    97: ((0x42fc00,0x430000),(0x49a000,0x4a6000)),
    69: ((0x403600,0x405000),(0x4b9e00,0x4cc000),(0x4e4e00,0x4f1000)),
    61: ((0x403600,0x405000),(0x4baa00,0x4cd000),(0x4e5c00,0x4f1000)),
}
DATA = {
    97: ((0x4c3000,0x4c4000),),
    69: ((0x502400,0x504000),(0x506600,0x508000),(0x509800,0x50b000)),
    61: ((0x4fca00,0x4fe000),(0x503a00,0x505000),
         (0x507c00,0x50a000),(0x50ac00,0x50c000)),
}
TAIL = {69:0x4f1600,61:0x4f2400}
BASE = 0x400000
SECTION = struct.Struct('<8sIIIIIIHHI')

def check(value,message):
    if not value:
        raise ValueError(message)

def compact(year,raw):
    name,expected,delta=INPUTS[year]
    check(sha256(raw).hexdigest()==expected, 'Unsupported intermediate '+name)
    b=bytearray(raw)
    def ui(i):return struct.unpack_from('<I',b,i)[0]
    def us(i):return struct.unpack_from('<H',b,i)[0]
    def put(i,v):struct.pack_into('<I',b,i,v)
    pe=ui(60)
    opt=pe+24
    header=ui(opt+60)
    table=opt+us(pe+20)
    count=us(pe+6)
    sections=[SECTION.unpack_from(b,table+40*i) for i in range(count)]
    byname={s[0].rstrip(b'\0'):s for s in sections}
    check(ui(opt+28)==BASE and ui(opt+32)==4096 and ui(opt+36)==512 and
          header==1024 and not any(b[table+40*count:header]), 'PE layout')
    def off(va):
        for _,vs,rva,n,at,*_ in sections:
            i=va-(BASE+rva)
            if 0<=i<min(vs,n):return at+i
        raise ValueError('Unbacked address %x'%va)
    ranges=[(a+delta,z+delta) for a,z in RASTER]
    virtual_code=list(TEXT[year])
    _,vs,rva,_,_,*_=byname[b'.text']
    if year in TAIL:
        virtual_code.append((TAIL[year],BASE+rva+vs))
    def lost(va):
        return any(a<=va<z for a,z in virtual_code)
    check(not lost(BASE+ui(opt+16)), 'Unexpected entry point')

    # Rebuild relocations, retaining the complete ordered list of live
    # HIGHLOW entries. ABSOLUTE is only needed to DWORD-align each block.
    directory=opt+96
    rr=directory+5*8
    rel=off(BASE+ui(rr))
    end=rel+ui(rr+4)
    p=rel
    rebuilt=bytearray()
    raster=live=0
    while p<end:
        page,length=ui(p),ui(p+4)
        check(8<=length<=end-p and length%4==0 and not page%4096, 'Relocation block')
        entries=[]
        for i in range(p+8,p+length,2):
            fix=us(i)
            if fix>>12==0:continue
            check(fix>>12==3,'Unknown relocation type')
            va=BASE+page+(fix&4095)
            if any(a<=va<z for a,z in ranges):
                raster+=1
            check(not lost(va) and not lost(va+3) and not lost(ui(off(va))),
                  'Live pointer into removed code at %x'%va)
            entries.append(fix)
            live+=1
        if entries:
            if len(entries)%2:entries.append(0)
            rebuilt+=struct.pack('<II%dH'%len(entries),page,8+2*len(entries),*entries)
        p+=length
    check(raster==1526 and live==1526+{97:27347,69:23127,61:23154}[year],'Relocation counts')
    relsection=byname[b'.reloc']
    check(rel==relsection[4] and len(rebuilt)<=end-rel and
          not any(b[end:rel+relsection[3]]),'Unexpected relocation data')
    b[rel:rel+relsection[3]]=rebuilt.ljust(relsection[3],b'\0')
    put(rr+4,len(rebuilt))

    # The London linker appended three non-mapped records between
    # .reloc and .fxcode. Keep game debug features and their strings.
    first=relsection[4]+relsection[3]
    last=byname[b'.fxcode'][4]
    debug=directory+6*8
    if year!=97:
        check(not ui(pe+12) and not ui(pe+16) and ui(debug+4)==84 and
              last-first==0xbc00,'Unexpected debug directory')
        at=off(BASE+ui(debug))
        cursor=first
        for i,typ in enumerate((4,3,2)):
            q=at+28*i
            n,pos=ui(q+16),ui(q+24)
            check(ui(q+12)==typ and ui(q+20)==0 and cursor<=pos<pos+n<=last and
                  not any(b[cursor:pos]),'Unexpected debug record')
            cursor=pos+n
        check(not any(b[cursor:last]),'Unexpected data beside debug records')
        b[at:at+84]=bytes(84)
        put(debug,0)
        put(debug+4,0)
        struct.pack_into('<H',b,pe+22,us(pe+22)|0x200)
    else:
        check(first==last and not ui(debug),'Unexpected debug data')

    for a,z in ranges:
        i,j=off(a),off(z-1)+1
        check(j-i==z-a,'Noncontiguous rasteriser')
        check(not any(a<h and z>l for l,h in virtual_code),'Live rasteriser in file gap')

    out=b[:header]
    headers=[]
    costs={}
    # Rebuild only the physical layout. The original compiler accounts
    # for each section's aligned virtual size in its optional-header
    # totals. Those totals and SizeOfImage remain correct after splitting.
    for tag,vs,rva,n,pos,rp,lp,nr,nl,flags in sections:
        tag=tag.rstrip(b'\0')
        check(not (rp or lp or nr or nl),'Unexpected COFF records')
        beg=BASE+rva
        start=beg
        orig_size=len(out)
        holes=TEXT[year] if tag==b'.text' else DATA[year] if tag==b'.data' else ()
        def append(end,data_end,idx):
            v=end-start
            size=data_end-start
            check(0<size and size%512==0 and v>0 and size<=((v+511)&~511) and
                  start%4096==0 and data_end<=beg+n,'Invalid section slice')
            label=tag if idx==0 else tag+str(idx).encode('ascii')
            headers.append(SECTION.pack(label,v,start-BASE,size,len(out),0,0,0,0,flags))
            out.extend(b[pos+start-beg:pos+data_end-beg])
        for idx,(a,z) in enumerate(holes):
            pad=0xcc if tag==b'.text' else 0
            check(start<a<z<beg+vs and b[pos+a-beg:pos+z-beg]==bytes([pad])*(z-a),
                  'Unexpected content in section gap')
            append(z,a,idx)
            start=z
        data_end=beg+n
        if tag==b'.text' and year in TAIL:
            data_end=TAIL[year]
            check(b[pos+data_end-beg:pos+vs]==b'\xcc'*(beg+vs-data_end) and
                  not any(b[pos+vs:pos+n]),'London end padding')
        elif tag==b'.reloc':
            data_end=beg+((len(rebuilt)+511)&~511)
        elif tag in (b'.data',b'.rdata',b'.idata'):
            while data_end-start>512 and not any(b[pos+data_end-beg-512:pos+data_end-beg]):
                data_end-=512
        append(beg+vs,data_end,len(holes))
        costs[tag.decode('ascii')]=n-(len(out)-orig_size)
    check(table+40*len(headers)<=header and not len(out)%512 and
          len(out)+sum(costs.values())+last-first==len(raw),'Layout accounting')
    out[table:table+40*len(headers)]=b''.join(headers)
    struct.pack_into('<H',out,pe+6,len(headers))
    print('Game',year,len(raw),'->',len(out),'bytes. Saved',len(raw)-len(out),
          'including debug',last-first,'sections',costs,'live relocations',live)
    return bytes(out)
