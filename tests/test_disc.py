"""Execute the 1997 game's menu decision in the packaged GTA.EXE."""
from pathlib import Path
from struct import pack
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_ESP, UC_X86_REG_EIP
from pe import PE

def check(image,delta):
    u=Uc(UC_ARCH_X86,UC_MODE_32)
    buf=image.relocated(delta)
    u.mem_map(image.base+delta,len(buf))
    u.mem_write(image.base+delta,bytes(buf))
    stack=0x3000000
    u.mem_map(stack,0x2000)
    def read(va,n=1):return bytes(u.mem_read(va+delta,n))
    def write(va,data):u.mem_write(va+delta,data)
    visits=[]
    u.hook_add(UC_HOOK_CODE,lambda uc,addr,size,_:visits.append(addr-delta))
    assert read(0x4bfae0,4)==bytes(4)
    for available,minutes in [(0,0),(1,0),(1,58),(1,59),(1,60)]:
        # Simulate the audio state, then enter the real menu dispatcher.
        write(0x4c0268,bytes([available]))
        write(0x678df8,pack('<I',3000))
        write(0x678e5c,pack('<I',3000+60000*minutes))
        write(0x4bedc0,b'\0')
        visits.clear()
        u.reg_write(UC_X86_REG_ESP,stack+0x1000)
        u.emu_start(0x40738d+delta,0x407859+delta,count=40)
        assert u.reg_read(UC_X86_REG_EIP)==0x407859+delta
        assert 0x4073a5 in visits and 0x458a70 not in visits and 0x471f00 not in visits
        assert read(0x4bedc0)==b'\1' and read(0x4c0268)==bytes([available])
        assert u.reg_read(UC_X86_REG_ESP)==stack+0x1000

if __name__=='__main__':
    image=PE(Path(__file__).resolve().parents[1]/'gtawin/GTA.EXE')
    for delta in (0,0x1000000):check(image,delta)
    print('GTA menu passed all 10 disc cases. Audio availability preserved.')
