/* State 9 is Options in all three games. The stock handler owns navigation,
   sounds, the first five settings and its save file. Its two adjustment
   switches reject indices 5 and 6. We draw these two rows in FxMenu.
   Let it apply Up/Down before matching Left/Right to the resulting row. */
typedef void (__cdecl *OptionDrawFn)(int,int,const char *);
static int rendererOption, vsyncOption, videoStep, drawingOptions;

static int configured_renderer(void) {
    int id=video_requested();
    /* A missing preference follows the active driver. Keep an explicit
       preference visible even after the launch selected a fallback. */
    if (id==VIDEO_GLIDE || id==VIDEO_D3D || id==VIDEO_DD) return id;
    return video_current();
}

static void draw_renderer_option(void) {
    if (!drawingOptions) return;
    int cursor=NUM(0x4cb880);
    if (cursor==6) {
        if (videoStep>0)
            rendererOption=rendererOption==VIDEO_DD ? VIDEO_GLIDE : rendererOption*2;
        if (videoStep<0)
            rendererOption=rendererOption==VIDEO_GLIDE ? VIDEO_DD : rendererOption/2;
    }else if (cursor==7 && videoStep) vsyncOption=!vsyncOption;
    videoStep=0;
    /* The longest label measures 318 pixels at x=196 in F_MTEXT.FON.
       The game draws its animated key only on the selected row. */
    int available=video_available() & rendererOption;
    const char *label;
    if (rendererOption==VIDEO_GLIDE)
        label=available ? "Renderer: 3Dfx" : "Renderer: 3Dfx (Unavailable)";
    else if (rendererOption==VIDEO_D3D)
        label=available ? "Renderer: Direct3D" : "Renderer: Direct3D (Unavailable)";
    else
        label=available ? "Renderer: DirectDraw" : "Renderer: DirectDraw (Unavailable)";
    GAME(0x41efc0,OptionDrawFn)(6,cursor,label);
    GAME(0x41efc0,OptionDrawFn)(7,cursor,vsyncOption?"VSync: On":"VSync: Off");
}

/* GTA calls this once per visible city, after applying input. The first
   byte of each loaded font is its number of glyphs. A deselected city
   finishes its current cycle and rests at zero, even after a long stall. */
static U cityTicks;
typedef void (__cdecl *GlyphFn)(const Byte *,int,int,const Byte *);
API void FxCityGlyph(const Byte *font,int x,int y,const Byte *glyph) {
    static const int row[4] = {1,-1,2,0}; /* ID 1 is the results graphic */
    Byte timed[2] = {0,0};
    GlyphFn draw=GAME(0x41e370,GlyphFn);
    for (U id=0; id<4; ++id) {
        if (font != ((const Byte **)PTR(0x57e838))[id]) continue;
        if (!font || !*font) return;
        U count=*font, frame;
        if (id==1) {
            Byte *result=(Byte *)PTR(0x4bf078);
            frame=(*result + cityTicks) % count;
            *result=(Byte)frame;
        } else {
            int *counter=(int *)PTR(0x4bf018) + id;
            U player=*(Byte *)PTR(0x4cae70), mode=(U)NUM(0x4bedb0);
            int selected=-1;
            if (player<8 && mode<2)
                __builtin_memcpy(&selected,(void *)PTR(0x4cac1f + 79*player + 4*mode),4);
            frame=(U)*counter % count;
            if (selected==row[id]) frame=(frame + cityTicks) % count;
            else if (frame) frame=cityTicks>=count-frame ? 0 : frame+cityTicks;
            *counter=(int)frame;
        }
        timed[0]=(Byte)(frame+1);
        glyph=timed;
        break;
    }
    draw(font,x,y,glyph);
}

/* The four front-end key drawing routines each increment their own
   counter once before choosing one of 13 glyphs. Seed them together
   on each dispatch. The original background uses 83 ms per frame.
   Keep the fractional time, including when the Win32 clock wraps. */
typedef int (__cdecl *FrontEndFn)(int);
API int FxFrontEnd(int keys) {
    static U last,phase,blink;
    static int running,previous=-1;
    static U screenTime,carry,silentStart;
    setup();
    U now = GetTickCount();
    if (!running) {
        running = 1;
        last = now;
    }
    U ticks = (now - last) / 83u;
    last += ticks * 83u;
    cityTicks=ticks;
    phase = (phase + ticks) % 13u;
    NUM(0x4bf010) = NUM(0x4bf634) = NUM(0x4bf638) = NUM(0x4bf63c) = (int)phase;
    /* Each highlighted row used to advance a redraw counter, so two
       scores in the same table could even show opposite phases. Supply
       one time sample for all rows and retain GTA's visibility checks.
       24 is the common period of the 6-tick score and 8-tick caret. */
    blink = (blink + ticks) % 24u;
    Byte score = (Byte)(blink % 6u);
    *(Byte*)PTR(0x4bf000) = *(Byte*)PTR(0x4bf004) = score;
    for (int i=0; i<4; i++) ((Byte*)PTR(0x4bf008))[i] = score;
    NUM(0x4bf028) = NUM(0x4bf02c) = (int)(blink % 8u);
    /* One trip through the front-end dispatcher. Wait only after a
       menu paint that stayed in the menu. Exclude the timed cutscene
       (state 1), transitions out, and calls with no displayed frame. */
    U before=menuFrames;
    int state=NUM(0x4ca9c0);
    if (state==9) {
        drawingOptions=1;
        if (!rendererOption || previous!=9) {
            rendererOption=configured_renderer();
            vsyncOption=vsync_enabled();
        }
        /* Enter wins over Esc. Ignore an adjustment on the exit frame. */
        if (keys & 0x30) {
            if (!(keys & 0x10)) vsyncOption=vsync_enabled();
            else if (vsyncOption!=vsync_enabled()) set_vsync(vsyncOption);
            int saved=configured_renderer();
            if (!(keys & 0x10) || !(video_available() & rendererOption))
                rendererOption=saved;
            else if (rendererOption!=saved && !video_choose(rendererOption))
                rendererOption=saved;
            keys &= ~0x0c;
        }
        videoStep=((keys>>3)&1)-((keys>>2)&1);
    }
    if (state==10) {
        /* Credits normally scroll two pixels per 40 ms. Keep fractional
           time on slow displays, but never jump past the final line. */
        U elapsed = now-screenTime;
        if (previous!=10) carry=40;
        else carry+=elapsed>160u ? 160u : elapsed;
        U pixels=2*(carry/40);
        carry%=40;
        U line=(U)NUM(0x4cb8c8);
        if (line && pixels>line) pixels=line;
        NUM(0x4bf030)+=(int)pixels;
    } else if (state==1) {
        /* Only the no-audio path reads this counter. With audio, GTA
           indexes its animation directly from playback time / 100. */
        if (previous!=1) silentStart=now;
        NUM(0x4beffc)=(int)(((now-silentStart)/100u)%192u);
    }
    previous=state;
    screenTime=now;
    int result=GAME(0x406610, FrontEndFn)(keys);
    drawingOptions=0;
    if (state==9 && (keys & 0x30)) rendererOption=0;
    /* Both the native drawing code and the page flip have returned.
       A request deferred during focus loss can run after focus returns. */
    if (!result) video_apply_pending();
    if(!result && !in_game && state!=1 && menuFrames!=before){
        /* Target 25 redraws per second. Include draw time and the driver's
           swap wait in the 40 ms. No catch-up burst after a stall.
           Dispatch queued messages and refill music without consuming
           GTA's next keystroke. Subtraction handles clock rollover. */
        for(;;){
            U spent=GetTickCount()-now;
            if(spent>=40u)break;
            Sleep(spent<36u?4u:40u-spent);
            pump();
        }
    }
    return result;
}
