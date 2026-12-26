"""Options layout and timed animations in the October 1997 front end."""

CALLS = {
    'FxFrontEnd': (0x406610, [0x42739a]),
    'FxCityGlyph': (0x41e370, [0x4080a3,0x40b299]),
}


def apply(exe, off):
    # Keep both five-entry left/right jump tables and their bounds checks.
    # The two new rows reach the default branch and are drawn inside FxMenu.
    for va, original, index in (
            (0x408c1b, 'c7 05 80 b8 4c 00 05 00 00 00', 6),
            (0x408c42, '83 f8 05', 2)):
        pos = off(va - 0x400000)
        expected = bytes.fromhex(original)
        if exe[pos:pos+len(expected)] != expected:
            raise ValueError(f'Unexpected Options wrap instruction at {va:08x}')
        exe[pos+index] = 7

    # The silent sequence already gets its elapsed time from FxFrontEnd.
    pos = off(0x40a88b - 0x400000)
    if exe[pos:pos+3] != bytes.fromhex('8d 46 01'):
        raise ValueError('Unexpected silent sequence instruction')
    exe[pos+2] = 0

    # FxFrontEnd and FxCityGlyph supply elapsed-time counters. Keep the
    # per-row flags, compare/jump, text drawing and input logic.
    for va, original in (
            (0x406d83, 'fe c0'), (0x409dca, 'fe c0'), (0x40b172, 'fe c0'),
            (0x408718, '40'), (0x409ebc, '40'), (0x408063, '40'),
            (0x40b2a7, 'fe c1'), (0x40981e, '83 c0 02')):
        pos = off(va - 0x400000)
        expected = bytes.fromhex(original)
        if exe[pos:pos+len(expected)] != expected:
            raise ValueError(f'Unexpected menu counter instruction at {va:08x}')
        exe[pos:pos+len(expected)] = bytes([0x90])*len(expected)
