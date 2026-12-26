"""London Win32 display, game loop and keyboard bindings."""
def calls(year):
    if year not in (61,69): raise ValueError(year)
    k=year==61
    return {name:pair[k] for name,pair in {
      'FxInit': ((0x4023a1,[0x44aeb8]),(0x4023e7,[0x44b1f8])),
      'FxShutdown': ((0x401f91,[0x44b065]),(0x401f9b,[0x44b3a5])),
      'FxFatal': ((0x4beee0,[0x430f92]),(0x4bfc00,[0x431272])),
      'FxFlush': ((0x40316b,[0x444921,0x44af19,0x44b3df,0x4628a5]),
                  (0x4031ca,[0x444c01,0x44b259,0x44b71f,0x4630b5])),
      'FxKey': ((0x40107d,[0x444b28,0x444b6e,0x444bb4,0x444c08,0x44af2c]),
                (0x40107d,[0x444e08,0x444e4e,0x444e94,0x444ee8,0x44b26c])),
      'FxMenu': ((0x40272a,[0x43dfc0]),(0x402770,[0x43e290])),
      'FxMovieFrame': ((0x40107d,[0x4629d4]),(0x40107d,[0x4631e4])),
      'FxPalette': ((0x402f18,[0x462943,0x462a30]),(0x402f72,[0x463153,0x463240])),
      'FxMovieRect': ((0x4bad60,[0x46299f]),(0x4bba80,[0x4631af])),
      'FxMovieClear': ((0x4bd5b0,[0x462a00]),(0x4be2d0,[0x463210])),
      'FxMovieEnd': ((0x4baae0,[0x462a27]),(0x4bb800,[0x463237])),
      'FxLoadMode': ((0x402301,[0x43c180]),(0x402347,[0x43c437])),
      'FxPicker': ((0x401dc5,[0x4427a2]),(0x401dcf,[0x442a82])),
      'FxSavedMode': ((0x4025b8,[0x436a66]),(0x4025fe,[0x436d35])),
      'FxDraw': ((0x401b90,[0x41f425]),(0x401b95,[0x41f6b5])),
      'FxPresent': ((0x401be0,[0x41f397]),(0x401be5,[0x41f627])),
      'FxFinish': ((0x40272a,[0x41f441]),(0x402770,[0x41f6d1])),
      'FxMode': ((0x402950,[0x41f8b3,0x43e1e2,0x4628df]),
                 (0x4029a0,[0x41fb43,0x43e4b2,0x4630ef])),
      'FxFindSessions': ((0x401181,[0x438192]),(0x401181,[0x438462])),
      'FxCreateSession': ((0x402ef5,[0x438595]),(0x402f4f,[0x438865])),
      'FxNotice': ((0x4dc350,[0x4d4c43,0x4d839e,0x4de3f2]),
                   (0x4dd0a0,[0x4d5963,0x4d90ee,0x4df142])),
    }.items()}

def mapping(year):
    k=year==61
    result={
      # Synchronous DirectPlay provider calls and the CRT message helper.
      0x466770:0x4b1d80+k*0xd00, 0x466900:0x4b1f20+k*0xd00,
      0x4b4f00:0x4dc350+k*0xd50, 0x657c70:0x84a158+k*0x1c20,
      # Original saved display byte, picker, leave-level and view helpers.
      0x4caa94:0x56f294+k*0x1c08, 0x46c9a0:0x4acdb0+k*0xb90,
      0x672a78:0x842860+k*0x1c10, 0x672514:0x8422fc+k*0x1c10,
      0x42eb60:0x441f70+k*0x2e0, 0x465a80:0x484b90+k*0x8f0,
      0x4a7e6b:0x4b5c1b+k*0xd20, 0x4a7eba:0x4b5c6a+k*0xd20,
      0x4267f0:0x4b1a30+k*0xd00, 0x57fae4:0x84a12c+k*0x1c24,
      0x4bfa98:0x84a140+k*0x1c24,
    }
    for old,new in {
      0x5f5558:0x562098, 0x5f555c:0x56209c, 0x5f5560:0x5620a0, 0x5f5564:0x5620a4,
      0x4bfc28:0x5620a8, 0x4bfc2c:0x5620ac, 0x4bfc30:0x5620b0, 0x4bfc38:0x5620b4,
      0x4bfc40:0x5620b8, 0x4bfc44:0x5620bc, 0x4bfc48:0x5620c0,
      0x5f3aa0:0x5605e0, 0x5f3aa4:0x5605e4, 0x5f3aa8:0x5605e8,
      0x5f3ab4:0x5605f4, 0x5f3ab8:0x5605f8, 0x5f3abc:0x5605fc,
      0x5f3ac0:0x560600, 0x5f3ac8:0x560608, 0x736cc0:0x570850, 0x737034:0x570bc4
    }.items():result[old]=new+k*0x1c08
    for old,new in {
      0x57fd60:0x837578, 0x57fb10:0x837328, 0x57fd28:0x837540,
      0x57ff70:0x837788, 0x57ff68:0x837780, 0x57fd24:0x83753c
    }.items():result[old]=new+k*0x1c10
    return result

def retired(year):
    # Leave mode records/getter, CRT cleanups, DirectPlay, game assembly
    # and the complete Miles import stub table in their original locations.
    k=year==61
    d=k*0x290
    code=[(a+d,b+d) for a,b in [(0x41f540,0x41f7a0),(0x41f930,0x41fdc0),
          (0x41fec0,0x420640),(0x420730,0x4207d0)]]
    code.extend([(0x442500+k*0x2e0,0x442521+k*0x2e0),
                 (0x4b9c50+k*0xd20,0x4ccc64+k*0xd20)])
    # Retire now-unreferenced incremental linker thunks to those procedures.
    for t in [0x40107d,0x401f91+k*10,0x4023a1+k*70,0x40272a+k*70,0x402950+k*80,
              0x402f18+k*90,0x40316b+k*95,0x401be0+k*5]:
        code.append((t,t+5))
    return tuple(code), (0x502598+k*0x1498,0x508f40+k*0x1498)

def adapt(year,filename,text):
    if filename=='display.inc':
        # Retain the original 640-wide indexed page and incremental blits.
        # The 320x200 London frame begins at (160,120) on that page.
        for old,new in (
            ('a 20-line offset','a zero offset'),
            ('MOVIE_CANVAS=0','MOVIE_CANVAS=1'),
            ("""/* Original cdecl callers remove their own rectangle arguments. The frame
   is presented in full once per decoded image, independent of dirty rects. */
API void FxMovieRect(void){}""",
             """/* London supplies unscaled source and destination rectangles.
   Keep previous pixels between updates and apply the palette at display time. */
API void FxMovieRect(void *dst,void *src,int x,int y,int x1,int y1,
                     int dx,int dy,int dx1,int dy1){
    (void)dst;(void)src;
    if(!movie)return;
    if(x<0||y<0||x1>W||y1>H||x1<=x||y1<=y)return;
    if(dx<0||dy<0||dx1>W||dy1>H||dx1<=dx||dy1<=dy)return;
    if(x1-x!=dx1-dx||y1-y!=dy1-dy)return;
    for(int j=0;j<y1-y;j++){
        Byte *to=(Byte*)ui+W*(dy+j)+dx;
        const Byte *from=movie[y+j]+x;
        for(int i=0;i<x1-x;i++)to[i]=from[i];
    }
}"""),
        ):
            if text.count(old)!=1:raise ValueError('Unexpected movie template '+old)
            text=text.replace(old,new)
    return text.replace('GTAWFX.INI', f'GTA{year}FX.INI').replace('GTA_VIDEO17',f'GTAL{year}_VIDEO17').replace('Grand Theft Auto',
        f'GTA London 19{year}').replace('Oct 1997 Windows build',f'London 19{year} Windows build')
