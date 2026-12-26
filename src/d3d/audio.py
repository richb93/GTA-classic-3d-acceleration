"""London 1969 and 1961 music adapters for the shared Windows renderer.

Each map is keyed by the original GTA virtual address in the M5a source.
The patcher verifies the full source EXE digest before using these sites.
"""

import struct
from pathlib import Path

# London 1969, London 1961. These calls reach the compiler's incremental
# link stubs. Internal calls from the DLL use verified function bodies.
SITES = (
    ('FxProbe', (0x402e41, 0x44b3ee), (0x402e9b, 0x44b72e)),
    ('FxEndAudio', (0x4017bc, 0x40aa85), (0x4017bc, 0x40aaf5)),
    ('FxLondonDisc', (0x402ba3, 0x436ac9), (0x402bf3, 0x436d98)),
)

def calls(year):
    if year not in (69,61): raise ValueError('Unknown game')
    return {name:(pair[0],[pair[1]]) for name,a,b in SITES
            for pair in [a if year==69 else b]}

# The two imports lists are identical, offset by 0x1000 in the 1961 IAT.
MILES = {
    0x787570: 0x85899c,  # _AIL_redbook_position@4
    0x787580: 0x85894c,  # _AIL_set_sample_loop_count@8
    0x787584: 0x8589a0,  # _AIL_set_sample_volume@8
    0x787588: 0x858948,  # _AIL_set_sample_type@12
    0x787590: 0x858954,  # _AIL_allocate_sample_handle@4
    0x787594: 0x85895c,  # _AIL_waveOutClose@4
    0x7875ac: 0x858970,  # _AIL_redbook_volume@4
    0x7875b0: 0x858978,  # _AIL_redbook_set_volume@8
    0x7875b4: 0x85897c,  # _AIL_redbook_play@12
    0x7875b8: 0x858988,  # _AIL_redbook_open@4
    0x7875bc: 0x858980,  # _AIL_redbook_status@4
    0x7875c0: 0x85898c,  # _AIL_redbook_stop@4
    0x7875c4: 0x858990,  # _AIL_redbook_close@4
    0x7875c8: 0x858994,  # _AIL_redbook_tracks@4
    0x7875cc: 0x858998,  # _AIL_redbook_track_info@16
    0x7875f4: 0x858910,  # _AIL_sample_status@4
    0x7875f8: 0x85890c,  # _AIL_end_sample@4
    0x787600: 0x858960,  # _AIL_release_sample_handle@4
    0x787604: 0x858900,  # _AIL_set_sample_pan@8
    0x787608: 0x8588fc,  # _AIL_set_sample_playback_rate@8
    0x78760c: 0x8588f8,  # _AIL_set_digital_master_volume@8
    0x787620: 0x8588f0,  # _AIL_waveOutOpen@16
}

MEMORY = {
    0x57f6f4: (0x83276c, 0x83437c),  # digital driver
    0x4bf908: (0x8327e8, 0x8343f8),  # digital driver open
    0x4c0238: (0x50ffa4, 0x51142c),  # audio live
    0x4c0248: (0x4f6d58, 0x4f7d58),  # Red Book volume
    0x4c0268: (0x4f6d78, 0x4f7d78),  # audio data available
    0x4c19a0: (0x55e874, 0x56047c),  # Red Book open
    0x4c1a38: (0x55e8a8, 0x5604b0),  # saved CD mixer volume
    0x4caa91: (0x56f291, 0x570e99),  # menu music volume
    0x678df0: (0x55e300, 0x55ff08),  # Red Book handle
    0x471070: (0x4147d0, 0x414a10),  # close Red Book
    0x420910: (0x4970e0, 0x497a10),  # close effects driver
    0x471e80: (0x415070, 0x4152b0),  # probe CD
    0x471050: (0x4147a0, 0x4149e0),  # open Red Book
    0x458200: (0x409ce0, 0x409d40),  # apply menu music volume
}

def mapping(year):
    if year not in (69,61): raise ValueError('Unknown game')
    d = {old:new + (0 if year==69 else 0x1000) for old,new in MILES.items()}
    d.update({old:new[year==61] for old,new in MEMORY.items()})
    return d

# The Miles sample-volume reader is new to the two Windows mission packs.
# While mixing, the game must get back the logical gain it set. Returning
# the scaled hardware value would apply the effects slider twice on resume.
READ_EFFECT = '''
API U WINAPI FxReadEffect(U s) {
    if(mixing)for(U i=0;i<effect_count;i++)
        if(effects[i]==s)return sample_level(levels[i]);
    return MSS(@SAMPLE_VOLUME@,U,U)(s);
}
'''

# Keep the M6 call signature so the same EXE can load this replacement
# DLL. Always enable the London front end, including on a CD launch with
# an empty drive. Miles still checks for media when it plays CD audio.
MENU_DISC = """
API int FxLondonDisc(void) { return 1; }
"""

def adapt(year, filename, text):
    if Path(filename).name!='music.inc': return text
    if year not in (69,61): raise ValueError('Unknown game')
    def replace(old,new):
        nonlocal text
        if text.count(old)!=1:raise ValueError('Unexpected music source around '+old)
        text=text.replace(old,new)
    replace('#define MUSIC_DIR "GTAMUSIC"', '#define MUSIC_DIR "GTALMUSIC"')
    replace('MAX_TRACK=11,', 'MAX_TRACK=16,')
    read=READ_EFFECT.replace('@SAMPLE_VOLUME@',hex(0x858914 if year==69 else 0x859914))
    replace('API void WINAPI FxMaster',read+'API void WINAPI FxMaster')
    return text+MENU_DISC

# Original M5a import slot, DLL export, expected number of references.
REDIRECTS = (
    (0x787570,'FxPosition@4',1),
    (0x787584,'FxEffect@8',11),
    (0x787590,'FxAllocate@4',2),
    (0x787594,'FxAudioClose@4',6),
    (0x7875b0,'FxVolume@8',2),
    (0x7875b4,'FxPlay@12',5),
    (0x7875b8,'FxOpen@4',2),
    (0x7875bc,'FxStatus@4',1),
    (0x7875c0,'FxStop@4',2),
    (0x7875c4,'FxClose@4',5),
    (0x7875c8,'FxTracks@4',1),
    (0x7875cc,'FxInfo@16',1),
    (0x787620,'FxAudioOpen@16',3),
    (0x78760c,'FxMaster@8',1),
    (None,'FxReadEffect@4',1),
)
NAMES=[name for _,name,_ in REDIRECTS]

def apply(year, exe, off, iat, relocated):
    slots=mapping(year)
    for i,(key,name,expected) in enumerate(REDIRECTS):
        old = slots[key] if key is not None else (0x858914 if year==69 else 0x859914)
        count=0
        for va in relocated:
            if not 0x410000<=va<0x4c0000:continue
            p=off(va-0x400000)
            if struct.unpack_from('<I',exe,p)[0]!=old:continue
            if exe[p-2:p] not in (b'\xff\x15',b'\x8b\x35',b'\x8b\x3d'):
                raise ValueError(f'Unexpected {name} operand at {va:x}')
            struct.pack_into('<I',exe,p,iat+4*i)
            count+=1
        if count!=expected:raise ValueError(f'{name}: {count} references, expected {expected}')
    # Only the 22.05 kHz gameplay code allocates all 17 stock voices.
    p=off(0x96e5b if year==69 else 0x9778b)
    if exe[p:p+4]!=b'\x6a\x11\x6a\x00':raise ValueError('Unexpected London voice preference')
    exe[p+1]=18
