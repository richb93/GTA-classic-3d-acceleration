"""London front-end branch and data bindings for the two verified Win32 builds.

Addresses in mapping() refer to the common 1997 source template. Calls target
the same native code as stock, including the London incremental-link thunks.
"""
import struct


def calls(year):
    if year == 69:
        return {
            'FxFrontEnd': (0x401ded, [0x44afb6]),
            'FxCityGlyph': (0x402ab3, [0x437b71,0x43bd87]),
            'FxSceneTime': (0x401370, [0x43adb7]),
        }
    if year == 61:
        return {
            'FxFrontEnd': (0x401df7, [0x44b2f6]),
            'FxCityGlyph': (0x402b03, [0x437e56,0x43c057]),
            'FxSceneTime': (0x401370, [0x43b087]),
        }
    raise ValueError('Expected London 69 or 61')


# Preferred VA in template, VA for 1969, VA for 1961.
_BINDINGS = [
    (0x41efc0,0x43d190,0x43d460), # native Options text and animated key
    (0x4cb880,0x56ff88,0x571a28), # Options cursor
    (0x41e370,0x43c870,0x43cb40), # draw font glyphs
    (0x406610,0x436560,0x436840), # stock front-end dispatcher
    (0x57e838,0x570338,0x571f40), # city fonts
    (0x4bf078,0x570040,0x571ae0), # animated results glyph
    (0x4bf018,0x570018,0x571ab8), # per-city glyph counters
    (0x4cae70,0x56f57e,0x57101b), # selected player
    (0x4bedb0,0x56ffe4,0x571a84), # single or multiplayer
    (0x4cac1f,0x56f3a5,0x570ef6), # current city in first player record
    (0x4bf010,0x570014,0x571ab4), # key in city selector
    (0x4bf634,0x570764,0x57236c), # key for menu type 1
    (0x4bf638,0x570768,0x572370), # key for menu type 2
    (0x4bf63c,0x57076c,0x572374), # key for menu type 3
    (0x4bf000,0x570004,0x571aa4), # high scores
    (0x4bf004,0x570008,0x571aa8), # personal scores
    (0x4bf008,0x57000c,0x571aac), # multiplayer scores, 4 bytes
    (0x4bf028,0x570028,0x571ac8), # player arrows
    (0x4bf02c,0x57002c,0x571acc), # name caret
    (0x4ca9c0,0x56f1bc,0x570dc4), # menu state
    (0x4cb8c8,0x56ffd0,0x571a70), # credit line height
    (0x4bf030,0x570030,0x571ad0), # credit scroll
    (0x4beffc,0x570000,0x571aa0), # silent scene
    (0x401370,0x401370,0x401370), # stock voice position thunk
]


def mapping(year):
    if year not in (69,61):
        raise ValueError('Expected London 69 or 61')
    return {a:(b if year==69 else c) for a,b,c in _BINDINGS}


def adapt(year,filename,text):
    if str(filename).split('/')[-1]!='music_menu.inc':
        return text
    if year not in (69,61):
        raise ValueError('Expected London 69 or 61')
    # London saves have much shorter player records. The silent loop uses
    # 295 steps, but the strips end earlier. Hold the final blank through
    # the padding so NUL cannot become a -48 subtitle or 208 glyph index.
    limit=291 if year==69 else 278
    for old,new in (
        ('79*player',('63' if year==69 else '39')+'*player'),
        ('NUM(0x4beffc)=(int)(((now-silentStart)/100u)%192u);',
         'U frame=((now-silentStart)/100u)%295u;\n'
         f'        NUM(0x4beffc)=(int)(frame<{limit}u ? frame : {limit-1}u);'),
        ('each increment their own\n   counter once before choosing one of 13 glyphs. Seed them together',
         'use separate counters\n   for their 13 glyphs. Set all four together'),
        ('The original background uses 83 ms per frame.',
         'Use the common 83 ms animation step.'),
        ('if (previous!=10) carry=40;', 'if (previous!=10) { carry=40; NUM(0x4bf030)=0; }'),
    ):
        if text.count(old)!=1:
            raise ValueError('Unexpected music_menu.inc template near '+old)
        text=text.replace(old,new)
    return text+f"""
/* Voice positions are in milliseconds. Preserve the original -1 (end)
   and -2 (no audio) signals and guard both edges of the timing strips. */
typedef int (__cdecl *SceneClockFn)(void);
API int FxSceneTime(void) {{
    int value=GAME(0x401370,SceneClockFn)();
    if (value < -2) return -2;
    return value < {limit*100} ? value : {limit*100-1};
}}
"""


def apply(year,exe,off):
    """Apply verified edits. The stock PE relocation entries remain valid."""
    if year not in (69,61):
        raise ValueError('Expected London 69 or 61')

    def edit(site,expected,replacement):
        at=off(site-0x400000)
        if len(expected)!=len(replacement) or exe[at:at+len(expected)]!=expected:
            raise ValueError('Unexpected menu code at %08X' % site)
        exe[at:at+len(expected)]=replacement

    # Allow two extra rows. Both five-entry adjustment switches already
    # check their bounds and default to the normal drawing path.
    shift=0 if year==69 else 0x2d0
    cursor=0x56ff88 if year==69 else 0x571a28
    mov=b'\xc7\x05'+struct.pack('<I',cursor)
    edit(0x4392d7+shift,mov+struct.pack('<I',5),mov+struct.pack('<I',7))
    edit(0x4392f6+shift,b'\x83\xf8\x05',b'\x83\xf8\x07')

    # The 1999 games use CRT clock calls to advance keys, city and
    # credits. Keep their stack cleanup but replace their independent
    # timers with the elapsed ticks sampled once in FxFrontEnd.
    timers = (
        [(0x401dd4,(0x437ce6,0x43d12f,0x43d1cf,0x43d26f)),
         (0x402d74,(0x437b4b,)),(0x40174e,(0x439bda,))] if year==69 else
        [(0x401dde,(0x437fcf,0x43d3ff,0x43d49f,0x43d53f)),
         (0x402dce,(0x437e30,)),(0x40174e,(0x439eaa,))]
    )
    for target,sites in timers:
        for site in sites:
            edit(site,b'\xe8'+struct.pack('<i',target-site-5),b'\x90'*5)

    # Scores, name caret, arrows, results glyph, silent cutscene.
    # Retain their conditional tests and all normal drawing calls.
    for uk,addon,pattern in (
        (0x437e76,0x438146,'fe c0'),
        (0x43a097,0x43a368,'fe c0'),
        (0x43ba17,0x43bce7,'fe c1'),
        (0x4384c7,0x438797,'40'),
        (0x43a1ec,0x43a4bc,'40'),
        (0x43bd9a,0x43c06a,'fe c0'),
        (0x43ade3,0x43b0b3,'40'),
    ):
        expected=bytes.fromhex(pattern)
        edit(uk if year==69 else addon,expected,b'\x90'*len(expected))
