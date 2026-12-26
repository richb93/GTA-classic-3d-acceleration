"""Link one freestanding x86 runtime into one Windows game image.

The compiler uses PE as an intermediate so absolute word fixups and the
public function names can be read without a PDB. No module loader, writable
code, temporary files or copied DLL image is needed by the installed game.
"""
from struct import pack
from struct import unpack_from, pack_into
def u32(data,p):
    return unpack_from('<I',data,p)[0]

def u16(data,p):
    return unpack_from('<H',data,p)[0]

class Image:
    def __init__(self, data):
        self.data = data
        pe = u32(data,60)
        assert data[:2]==b'MZ' and data[pe:pe+6]==b'PE\0\0L\x01'
        o = self.opt = pe+24
        assert u16(data,pe+20)==224 and u16(data,o)==0x10b
        self.base = u32(data,o+28)
        self.is_dll = bool(u16(data,pe+22)&0x2000)
        self.dirs = [unpack_from('<II',data,o+96+8*i) for i in range(16)]
        size = u32(data,o+56)
        assert 0<size<0x1000000
        buf = self.buf = bytearray(size)
        self.sec = {}
        self.hdr = {}
        for i in range(u16(data,pe+6)):
            s = o+224+40*i
            name,n,va,count,pos = unpack_from('<8s4I',data,s)
            name = name.rstrip(b'\0').decode('ascii')
            assert name not in self.sec and va%4096==0
            assert va+max(n,count)<=size and pos+count<=len(data)
            self.sec[name]=(va,n,count,pos,u32(data,s+36))
            self.hdr[name]=s
            buf[va:va+count] = data[pos:pos+count]
        self.imports = {}
        d = self.dirs[1][0]
        while any(buf[d:d+20]):
            p,_,_,module,slot=unpack_from('<5I',buf,d)
            p=p or slot
            dll=self.string(module).upper()
            assert dll and dll not in self.imports
            self.imports[dll]=rows=[]
            while u32(buf,p):
                ref=u32(buf,p)
                key=ref&65535 if ref>>31 else self.string(ref+2)
                assert u32(buf,slot)==ref
                rows.append((key,slot))
                slot+=4
                p+=4
            assert u32(buf,slot)==0
            d+=20
        if not self.is_dll:
            assert d+20==sum(self.dirs[1])

    def string(self,rva):
        return self.buf[rva:self.buf.index(0,rva)].decode('ascii')

    def exports(self):
        p=self.dirs[0][0]
        funcs,names,table,lookup,ordinals=unpack_from('<5I',self.buf,p+20)
        exports={}
        for i in range(names):
            symbol=self.string(u32(self.buf,lookup+4*i))
            j=u16(self.buf,ordinals+2*i)
            assert j<funcs
            exports[symbol]=u32(self.buf,table+4*j)
        return exports

    def fixups(self):
        p,count=self.dirs[5]
        end=p+count
        while p<end:
            page,n=unpack_from('<II',self.buf,p)
            assert n%4==0 and 8<=n<=end-p
            for a in range(p+8,p+n,2):
                fix=u16(self.buf,a)
                if not fix:continue
                assert fix>>12==3
                yield page+(fix&4095)
            p+=n

def rounded(n,alignment):
    return (n+alignment-1)&-alignment

def relocations(items):
    pages={}
    for a in sorted(items):pages.setdefault(a&~4095,[]).append(0x3000+(a&4095))
    table=bytearray()
    for page,entries in sorted(pages.items()):
        assert len(entries)==len(set(entries))
        if len(entries)%2:entries.append(0)
        table+=pack('<II%dH'%len(entries),page,8+2*len(entries),*entries)
    return table

def link(raw,meta,objects,rx,rw,base,api_slots):
    """Return merged code, new HIGHLOW records, writable size and virtual start."""
    code=bytearray()
    text=rw+4096
    def append(data,alignment=16):
        code.extend(bytes((-len(code))%alignment))
        at=text+len(code)
        code.extend(data)
        return at
    names=[]
    while (ref:=u32(meta,0x408+4*len(names))):
        names.append(meta[ref-rw+2:meta.index(0,ref-rw+2)].decode('ascii'))
    assert len(names) in (50,53)
    assert len(objects)==1
    images=[Image(objects[0])]
    tables={'KERNEL32.DLL':0xb00,'USER32.DLL':0xb80}
    imports={}
    for lib,offset in tables.items():
        syms=sorted({sym for img in images for sym,_ in img.imports.get(lib,()) if sym not in api_slots})
        assert len(syms)<24
        for i,sym in enumerate(syms):
            at=offset+i*4
            pack_into('<I',meta,at,append(sym.encode('ascii')+b'\0',1))
            imports[lib,sym]=rw+at
    layouts=[]
    for j,img in enumerate(images):
        assert img.is_dll and set(img.imports)<=set(tables)
        assert not any(n for i,(_,n) in enumerate(img.dirs) if i not in (0,1,5,6,12))
        assert not (set(img.sec)-{'.text','.rdata','.data','.reloc','.buildid'})
        start={}
        for name in ('.text','.rdata','.data'):
            va,vs,num,off,flags=img.sec[name]
            block=bytearray(img.data[off:off+num])
            if name=='.rdata':
                # Remove compiler export/import directories after reading them.
                for i in (0,1,12):
                    a,n=img.dirs[i]
                    assert va<=a and a+n<=va+num
                    block[a-va:a-va+n]=bytes(n)
            start[name]=append(block,32)
        def func(va):
            r,n,*_=img.sec['.text']
            assert r<=va<r+n
            return start['.text']+va-r
        exports=img.exports()
        assert sorted(names)==sorted(exports)
        data=img.sec['.data']
        assert data[2]%4==0
        count=len(img.imports.get('DDRAW.DLL',()))
        assert count==0
        vals=[start['.data'],data[2]//4,func(u32(img.data,img.opt+16)),count]
        vals.extend(func(exports[k]) for k in names)
        vals.append(0)
        pack_into('<I',meta,0x630+4*j,append(pack('<%dI'%len(vals),*vals)))
        layouts.append(start)
    state=rounded(text+len(code),4096)
    size=max(img.sec['.data'][1] for img in images)
    pack_into('<I',meta,0x63c,state)
    updates=[]
    for img,start in zip(images,layouts):
        refs={rva:api_slots.get(sym) or imports[lib,sym]
              for lib,items in img.imports.items() for sym,rva in items}
        def translate(va,site):
            if not site and va in refs:return refs[va]
            for name in ('.text','.rdata','.data'):
                r,n,stored,_,_=img.sec[name]
                if r<=va<r+n or (name=='.data' and va==r+n):
                    if site:
                        assert va+4<=r+stored
                        return start[name]+va-r
                    if name=='.data':return state+va-r
                    return start[name]+va-r
            # LLVM folds a negative displacement into the absolute base of
            # five indexed loads in the triangle rasteriser. The register
            # supplies the remaining offset into .data at run time.
            bias=va-img.sec['.data'][0]
            if not site and bias in (-68,-64,-60,-12,-8):
                return state+bias
            raise ValueError(f'Unmapped renderer address {va:x}')
        for fix in img.fixups():
            a=translate(fix,True)
            v=u32(img.buf,fix)
            assert u32(code,a-text)==v
            pack_into('<I',code,a-text,base+translate(v-img.base,False))
            updates.append(a)
    return code,relocations(updates),size,state

def assemble(raw,meta,objects,code,secs,slots,pe,o,cx,dx,rx,rw):
    """Append RX code and shared BSS. Preserve all existing game RVAs."""
    def get(p):return u32(raw,p)
    def put(p,n):pack_into('<I',raw,p,n)
    def pad(b):return b+bytes((-len(b))%512)
    video,added,sz,state=link(raw,meta,objects,rx,rw,get(o+28),slots)
    assert len(meta)==0xc00 and len(code)<=4096
    n=u16(raw,pe+6)
    assert n==len(secs) and dx==o+224+40*(n-1)
    h=get(o+60)
    h2=rounded(o+224+40*(n+2),512)
    assert h<=h2<=4096
    fix=secs['.reloc']
    rpos=get(fix+20)
    assert rpos+get(fix+16)==get(cx+20) and get(fix+12)==get(o+136)
    rel=raw[rpos:rpos+get(o+140)]+added
    assert len(rel)<=rx-get(fix+12)
    old_raw=get(cx+16)
    old_data=get(fix+16)+get(dx+16)
    for name,a in secs.items():
        if get(a+20):put(a+20,get(a+20)+h2-h)
    put(o+60,h2)
    put(o+16,rx+512)
    put(o+56,state+rounded(sz,4096))
    put(o+140,len(rel))
    put(o+4,get(o+4)+len(pad(code))-old_raw+len(pad(video)))
    put(o+8,get(o+8)+len(meta)+len(pad(rel))-old_data)
    put(o+12,get(o+12)+sz)
    put(fix+8,max(get(fix+8),len(rel)))
    put(fix+16,len(pad(rel)))
    put(cx+8,len(code))
    put(cx+16,len(pad(code)))
    put(cx+20,get(fix+20)+get(fix+16))
    put(dx+8,len(meta))
    put(dx+16,len(meta))
    put(dx+20,get(cx+20)+get(cx+16))
    pack_into('<H',raw,pe+6,n+2)
    head=raw[:h]+bytes(h2-h)
    pack_into('<8sIIII12xI',head,dx+40,b'.video',len(video),rw+4096,len(pad(video)),get(dx+20)+len(meta),0x60000020)
    pack_into('<8sIIII12xI',head,dx+80,b'.vstate',sz,state,0,0,0xc0000080)
    return bytes(head+raw[h:rpos]+pad(rel)+pad(code)+meta+pad(video))
