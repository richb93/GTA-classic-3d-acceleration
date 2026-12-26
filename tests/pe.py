from struct import unpack_from, pack_into
def u32(data,p):
    return unpack_from('<I',data,p)[0]

def u16(data,p):
    return unpack_from('<H',data,p)[0]

class PE:
    def __init__(self, path):
        data = self.data = path.read_bytes()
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
        at,n=self.dirs[0]
        assert at and n
        funcs,count,table,names,ordinals=unpack_from('<5I',self.buf,at+20)
        symbols=set()
        for i in range(count):
            index=u16(self.buf,ordinals+2*i)
            assert index<funcs
            va=u32(self.buf,table+4*index)
            assert any(lo<=va<lo+size and flags&0x20000000
                       for lo,size,_,_,flags in self.sec.values())
            symbols.add(self.string(u32(self.buf,names+4*i)))
        assert len(symbols)==count
        return symbols

    def relocated(self, delta):
        b=self.buf.copy()
        p,n=self.dirs[5]
        end=p+n
        while p<end:
            page,length=unpack_from('<II',b,p)
            assert 8<=length<=end-p and length%4==0
            for at in range(p+8,p+length,2):
                fix=u16(b,at)
                if not fix>>12:
                    continue
                assert fix>>12==3
                addr=page+(fix&4095)
                pack_into('<I',b,addr,(u32(b,addr)+delta)&0xffffffff)
            p+=length
        return b
