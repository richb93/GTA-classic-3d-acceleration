"""Repoint original x86 Miles operands, retaining the loader's HIGHLOW fixups."""
import struct

# Original IAT VA, wrapper's stdcall export, expected number of call and load sites.
REDIRECTS = (
    (0x787570, 'FxPosition@4', 7),
    (0x787584, 'FxEffect@8', 10),
    (0x787590, 'FxAllocate@4', 2),
    (0x787594, 'FxAudioClose@4', 6),
    (0x7875b0, 'FxVolume@8', 2),
    (0x7875b4, 'FxPlay@12', 17),
    (0x7875b8, 'FxOpen@4', 2),
    (0x7875bc, 'FxStatus@4', 5),
    (0x7875c0, 'FxStop@4', 9),
    (0x7875c4, 'FxClose@4', 5),
    (0x7875c8, 'FxTracks@4', 1),
    (0x7875cc, 'FxInfo@16', 1),
    (0x787620, 'FxAudioOpen@16', 3),
    (0x78760c, 'FxMaster@8', 1),
)
NAMES = [name for _,name,_ in REDIRECTS]

def apply(exe,off,iat,relocated):
    # Keep the sound system imports themselves unchanged. This covers
    # indirect CALLs and cached MOVs into ESI/EDI. Don't patch arbitrary data.
    for i,(old,name,expected) in enumerate(REDIRECTS):
        count=0
        for va in relocated:
            if not 0x420000 <= va < 0x472000: continue
            addr=off(va-0x400000)
            if struct.unpack_from('<I',exe,addr)[0]!=old: continue
            if exe[addr-2:addr] not in (b'\xff\x15', b'\x8b\x35', b'\x8b\x3d'):
                raise ValueError(f'Unexpected {name} operand at {va:x}')
            struct.pack_into('<I',exe,addr,iat+4*i)
            count+=1
        if count!=expected: raise ValueError(f'{name}: {count} references, expected {expected}')
    # Menu already has two spare voices. The gameplay code uses all 17.
    a=off(0x2072a)
    if exe[a:a+2]!=b'\x6a\x11': raise ValueError('Unexpected voice count')
    exe[a+1]=18
