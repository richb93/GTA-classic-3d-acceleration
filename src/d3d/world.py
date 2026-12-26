"""World, dynamic sprites and gameplay frame pacing for the two London PEs.

The UK executable factors the four map quadrants into a common helper.
The two block lookup calls receive world coordinates after the grid offsets
are applied. The second looks down a layer for an overlay. The original
software renderer's H/V entry points each take both walls and roofs. The
caller distinguishes them by indexing a different table of tile IDs.
"""
def _index(year):
    return {69: 0, 61: 1}[year]

def calls(year):
    # These are the literal destinations of the existing E8 instructions.
    # Some destinations are incremental linker jumps. The code called by
    # the DLL uses the resolved destinations in mapping() below.
    k = _index(year)
    return {
        'FxGameKey': (0x401582, [[0x442558], [0x442838]][k]),
        'FxBlock': [(0x401db1, [0x44d252, 0x44ddc8]),
                    (0x401dbb, [0x44d612, 0x44e188])][k],
        'FxActor': [(0x4a4cf0, [0x4a4c0a, 0x4a4c86]),
                    (0x4a5780, [0x4a569a, 0x4a5716])][k],
        'FxLayer': [(0x450630, [0x44d153]), (0x4509f0, [0x44d513])][k],
        'FxH': [(0x4b50a5, [0x44d5b6, 0x44d6a2, 0x44dd38, 0x44e424, 0x44eea1]),
                (0x4b5dc5, [0x44d976, 0x44da62, 0x44e0f8, 0x44e7e4, 0x44f261])][k],
        'FxV': [(0x4b53a2, [0x44d3e0, 0x44d4bd, 0x44dbb0, 0x44f38e, 0x44fd2b]),
                (0x4b60c2, [0x44d7a0, 0x44d87d, 0x44df70, 0x44f74e, 0x4500eb])][k],
        'FxTopH': [(0x4b50a5, [0x44d72a, 0x44da16, 0x44e5aa, 0x44f02f]),
                   (0x4b5dc5, [0x44daea, 0x44ddd4, 0x44e96a, 0x44f3ef])][k],
        'FxTopV': [(0x4b53a2, [0x44f9c8, 0x4503f1]),
                   (0x4b60c2, [0x44fd88, 0x4507b1])][k],
        'FxSlope': [(0x4b5780, [0x44e0ff, 0x44e31b, 0x44e649, 0x44eb03, 0x44ed91,
                                0x44f5df, 0x44f841, 0x44ffbf, 0x450265]),
                    (0x4b64a0, [0x44e4bf, 0x44e6db, 0x44ea09, 0x44eec3, 0x44f151,
                                0x44f99f, 0x44fc01, 0x45037f, 0x450625])][k],
        'FxSprite': [(0x4b58ec, [0x4a4675, 0x4a4ac1, 0x4a50ff]),
                     (0x4b660c, [0x4a5105, 0x4a5551, 0x4a5b8f])][k],
        'FxSpriteAlt': [(0x4b5a39, [0x4a463a, 0x4a4a8a, 0x4a50c8]),
                        (0x4b6759, [0x4a50ca, 0x4a551a, 0x4a5b58])][k],
    }

def mapping(year):
    k = _index(year)
    return {orig: pair[k] for orig,pair in {
        # CPU rasterisers retained in the game image.
        0x4a72f5: (0x4b50a5,0x4b5dc5),
        0x4a75f2: (0x4b53a2,0x4b60c2),
        0x4a79d0: (0x4b5780,0x4b64a0),
        0x4a7b3c: (0x4b58ec,0x4b660c),
        0x4a7c89: (0x4b5a39,0x4b6759),
        # Existing Windows functions
        0x427aa0: (0x44bcf0, 0x44c0b0), # map lookup
        0x4357f0: (0x4a4cf0, 0x4a5780), # actor draw
        0x42b630: (0x450630, 0x4509f0), # grid projection
        0x42efe0: (0x442480, 0x442760), # one game draw
        0x6552b0: (0x5604e0, 0x5620e8), # pre-world pass enabled
        0x40fff0: (0x44aa10, 0x44ad50), # enqueue objects
        0x428b40: (0x44d100, 0x44d4c0), # draw world
        0x46dbb0: (0x4ae290, 0x4aee20), # draw gameplay HUD
        0x5f3a4c: (0x8370e0, 0x838cf0), # label sprite base
        0x4c1790: (0x848bd8, 0x84a7f0),
        0x4c1794: (0x848bdc, 0x84a7f4),
        0x4360a0: (0x4a53a0, 0x4a5e30), # sprite lookup
        0x46d460: (0x4ad9f0, 0x4ae580), # key filter
        0x46c1e0: (0x4ac5f0, 0x4ad180), # remove HUD label
        0x46bfc0: (0x4ac330, 0x4acec0), # post HUD label
        # Gameplay state and timer
        0x657c4c: (0x80d5ac, 0x80f1b4), # current players
        0x657c50: (0x80d5b0, 0x80f1b8), # local player
        0x657c5c: (0x80d5bc, 0x80f1c4), # active player
        0x657c64: (0x80d5c4, 0x80f1cc), # initial players
        0x4c2dd0: (0x55ed08, 0x560910), # network mode
        0x6794ac: (0x8378e0, 0x8394f0), # timer ticks
        0x4c1a44: (0x8378e4, 0x8394f4), # timer running
        0x655034: (0x560264, 0x561e6c), # simulation limiter
        # Read-only inputs for the C display. Three 0x86-byte HUD slots.
        0x6783fc: (0x8481e4, 0x849df4), # C switch (byte)
        0x655074: (0x5602a4, 0x561eac), # suppress HUD (dword)
        0x677d5c: (0x847b44, 0x849754), # first HUD label
        0x672a74: (0x84285c, 0x84446c), # top strip
        0x4c17d0: (0x848c18, 0x84a838), # HUD scale
        0x4c17c0: (0x848c08, 0x84a828), # SUB font
        0x5f393c: (0x62868c, 0x62a294), # label palette, bank 1
        0x5f3a8c: (0x572ac8, 0x5746d0), # frame skip mode
        0x5f3a90: (0x572acc, 0x5746d4), # pause status
        0x5f3a94: (0x572ad0, 0x5746d8), # skip countdown
        # Two screen projection banks and seven clipping rectangles
        0x57ff88: (0x5b4cd8, 0x5b68e0),
        0x5f07a0: (0x6254f0, 0x6270f8),
        0x5f08a8: (0x6255f8, 0x627200), # highest rectangle X
        0x5f08ac: (0x6255fc, 0x627204),
        0x5f08b0: (0x625600, 0x627208),
        0x5f08b4: (0x625604, 0x62720c),
        # Indexed image data
        0x7829f8: (0x851328, 0x852f48), # native sprite transparency table
        0x7829fc: (0x85132c, 0x852f4c),
        0x782a00: (0x851330, 0x852f50),
        0x679648: (0x560198, 0x561da0), # ten mutable 16-byte slot records
    }.items()}

def adapt(year, filename, text):
    return text
