/* Win32 display and keyboard. Called by the game on its main thread.
   One Win32 window, also used after temporary desktop handoffs. */
enum { W=640, H=480, PITCH=W*2, MOVIE_CANVAS=0 };
static const char windowClass[]="GTA_VIDEO17";
static Byte (*movie)[W];
static int movieTop;
static U movieInfo[128],movieColors[256];
static U movieFrames,menuFrames;
static int closing,desktop,lastDirect=-1;
/* Window notifications can arrive synchronously inside the driver. The
   callback only updates input and requests a change. The outer pump
   owns the desktop handoff, outside all driver calls and HUD locks. */
static int away,suspended;
static void handle_focus(int wait);
static U q[512],held[256],head,tail;
static int in_game,gameSync;
/* Native key codes use nine bits. This event stays inside the window's
   local queue, before DirectPlay packs any of the player's commands. */
enum { LOCAL_VSYNC=0x200 };
static int vsync_enabled(void){return gameSync;}
static void set_vsync(int enabled){
    gameSync=!!enabled;
    logtxt(gameSync?"VSync: On\r\n":"VSync: Off\r\n");
    if(!ini[0] || !WritePrivateProfileStringA("Video","VSync",gameSync?"1":"0",ini))
        logtxt("Could not save VSync. Keeping selection for this session.\r\n");
}
static void toggle_vsync(void){
    set_vsync(!vsync_enabled());
    GAME(0x46c1e0,ClearLabelFn)(202);
    GAME(0x46bfc0,LabelFn)(gameSync?"VSync: On":"VSync: Off",202);
}

static void enqueue(U code) {
    U next=(tail+1)&511;
    if(next!=head){q[tail]=code;tail=next;}
}
static void keyevent(LPARAM param,int released) {
    U scan=((U)param>>16)&127,extended=((U)param>>24)&1;
    U id=scan+128*extended;
    if(!scan)return;
    if(released) {
        if(held[id])enqueue(held[id]|128);
        held[id]=0;
    } else if(!held[id]) {
        /* Test Shift at the press, before pumping the remaining messages.
           No matching F11 release is passed to the game for this chord.
           The window procedure filters key repeats using lParam bit 30. */
        if(in_game && id==0x57 && (held[0x2a] || held[0x36])){
            enqueue(LOCAL_VSYNC);
            return;
        }
        U code=scan;
        if(scan>=0x47 && scan<=0x53 && scan!=0x4a && scan!=0x4c && scan!=0x4e
                && (extended || !(GetKeyState(VK_NUMLOCK)&1)))code|=0x100;
        held[id]=code;
        enqueue(code);
    }
}
static void release_keys(void){
    for(int i=0;i<256;i++)if(held[i]){enqueue(held[i]|128);held[i]=0;}
}
static void focus_event(int lost){
    if(lost)release_keys();
    /* The dialog path hides the owner on purpose. Ignore the driver's
       own window changes during the handoff as well. */
    if(window && !desktop && !switching)away=lost;
}
static LRESULT CALLBACK proc(HWND hwnd,UINT message,WPARAM wp,LPARAM lp) {
    switch(message){
    case WM_CLOSE: closing=1;return 0;
    case WM_ERASEBKGND:return 1;
    case WM_SETCURSOR:SetCursor((desktop || away || suspended)?LoadCursorA(NULL,IDC_ARROW):NULL);return 1;
    case WM_SYSCOMMAND:
        if((wp&0xfff0)==SC_SCREENSAVE || (wp&0xfff0)==SC_MONITORPOWER ||
           (wp&0xfff0)==SC_KEYMENU)return 0;
        break;
    case WM_ACTIVATEAPP:focus_event(!wp);break;
    case WM_ACTIVATE:focus_event(LOWORD(wp)==WA_INACTIVE);break;
    case WM_SIZE:
        if(wp==SIZE_MINIMIZED)focus_event(1);
        break;
    case WM_KILLFOCUS:focus_event(1);return 0;
    case WM_SETFOCUS:focus_event(0);return 0;
    case WM_SYSKEYDOWN:
        if((wp==VK_TAB || wp==VK_ESCAPE) && (lp&(1L<<29)))break;
        if(wp==VK_F4 && (lp&(1<<29))){closing=1;return 0;}
        /* fall through */
    case WM_KEYDOWN:
        /* Ignore repeats of a key held across a focus change. */
        if(!desktop && !away && !suspended && !(lp&(1L<<30)))keyevent(lp,0);
        return 0;
    case WM_SYSKEYUP:
        if((wp==VK_TAB || wp==VK_ESCAPE) && (lp&(1L<<29))){
            keyevent(lp,1);
            break;
        }
        /* fall through */
    case WM_KEYUP:keyevent(lp,1);return 0;
    }
    return DefWindowProcA(hwnd,message,wp,lp);
}
static void close_log(void){
    if(logfile && logfile!=INVALID_HANDLE_VALUE)CloseHandle(logfile);
    logfile=NULL;
}
/* The game reads this descriptor once, immediately before SmackToBuffer.
   Withdraw both pointers before returning the indexed page to Windows. */
static void release_movie(void){
    if(!movie)return;
    if(NUM(0x4bfc30)==(int)(uintptr_t)movieInfo)NUM(0x4bfc30)=0;
    movieInfo[0x1a0/4]=0;
    VirtualFree(movie,0,MEM_RELEASE);
    movie=NULL;
    if(MOVIE_CANVAS){check_surfaces();release_ui();}
}
API void FxShutdown(void) {
    setup();
    if(hudLocked)unlock_hud();
    report_motion();reset_motion();
    if(uiWords)report_edges();
    release_movie();
    release_ui();music_stop();shut();release_dx();
    if(window){
        DestroyWindow(window);window=NULL;
    }
    close_log();
}
API void FxFatal(const char *reason) {
    setup();
    logtxt("Fatal: ");logtxt(reason);logtxt("\r\n");
    FxShutdown();
    MessageBoxA(NULL,reason,"Grand Theft Auto",MB_OK|MB_ICONERROR|MB_SETFOREGROUND);
    ExitProcess(1);
}
static void messages(void){
    MSG msg;
    music_pump();
    if(!window)return;
    while(PeekMessageA(&msg,NULL,0,0,PM_REMOVE)){
        if(msg.message==WM_QUIT){closing=1;break;}
        TranslateMessage(&msg);DispatchMessageA(&msg);
    }
    if(closing){FxShutdown();ExitProcess(0);}
}
/* Never release a surface from inside a COM callback or a live HUD
   mapping. Throw away a failed frame and recreate the device on the main
   thread. One retry until a successful Flip prevents endless resets. */
static void recover_display(void){
    if(!dxFault || !active || drawing || hudLocked || switching || desktop || suspended || away)return;
    if(tryRecover)FxFatal("Video display failure. For diagnostics set LogFile=1 under [General] in the game INI.");
    tryRecover=1;
    reset_motion();fpsLive=0;
    logtxt("Recreating lost video surfaces.\r\n");
    shut();
    if(!start())FxFatal("Could not recreate video surfaces. For diagnostics set LogFile=1 under [General] in the game INI.");
    lastDirect=-1;
    video_clear();
}
static void pump(void){
    messages();
    if(away || suspended)handle_focus(0);
    if(dxFault)recover_display();
}
API void FxFlush(void){pump();head=tail=0;}
API int FxKey(void){
    pump();
    while(head!=tail){
        U result=q[head];head=(head+1)&511;
        if(result!=LOCAL_VSYNC)return (int)result;
        /* Native HUD and file calls run on the game's input path, never
           inside a window callback or during a graphics driver change. */
        if(in_game && active && !desktop && !switching && !suspended && !away)
            toggle_vsync();
    }
    return 0;
}

/* The original F11 picker expects a packed 25-byte record for each mode.
   Keep the saved Windows display preference separate from the live index. */
#pragma pack(push,1)
typedef struct {char label[20]; Byte group; int *node;} Mode;
#pragma pack(pop)
_Static_assert(sizeof(Mode)==25,"incorrect GTA mode layout");
enum { NMODES=4 };
static int defaultMode=1;
static int nodes[NMODES][5];
static const int modeGeometry[NMODES][4]={
    {3,512,384,16},{7,W,H,16},{8,800,600,16},{12,1024,768,16}
};
static Mode modes[NMODES];
static const Mode modeNames[NMODES]={
    {"512x384x16",1,nodes[0]}, {"640x480x16",1,nodes[1]},
    {"800x600x16",1,nodes[2]}, {"1024x768x16",1,nodes[3]}
};
static const char *widths[NMODES];
static const char *const modeWidths[NMODES]={"512","640","800","1024"};
static const char *const rates[4]={"Original","30","60","Uncapped"};
static void save_rate(void){
    if(!ini[0] || !WritePrivateProfileStringA("Video","FrameRate",rates[rateMode],ini))
        logtxt("Could not save frame rate. Keeping selection for this session.\r\n");
}
static int selected=1, saved=1;
static int modeCount=NMODES;
/* Both the packed array and linked list must omit unavailable modes.
   Menu size is independent of the selected gameplay index. */
static void publish_modes(void){
    modeCount=0;
    for(int i=0;i<NMODES;i++)if(liveModes&(1u<<i)){
        int j=modeCount++;
        if(i==1)defaultMode=j;
        /* Rebuild from the full catalogue on every renderer change.
           A short list from a previous board must not overwrite it. */
        for(int k=0;k<4;k++)nodes[j][k]=modeGeometry[i][k];
        modes[j]=modeNames[i];modes[j].node=nodes[j];widths[j]=modeWidths[i];
    }
    saved=selected=defaultMode;
    for(int i=0;i<NMODES;i++)
        nodes[i][4]=(i+1<modeCount)?(int)(uintptr_t)nodes[i+1]:0;
    NUM(0x4bfc38)=(int)(uintptr_t)modes;
    NUM(0x4bfc40)=NUM(0x4bfc48)=0;NUM(0x4bfc44)=(int)(uintptr_t)nodes;
    NUM(0x5f3aa0)=NUM(0x5f3aa8)=0;NUM(0x5f3aa4)=modeCount;
    logtxt("F11 widths");
    for(int i=0;i<modeCount;i++){logtxt(" ");logtxt(widths[i]);}
    logtxt("\r\n");
}
static int directHUD=1, configuredHUD=1, preferredWidth=W, settingsRead;
static int use_direct_hud(void){
    /* Keep the replay allocation across temporary pauses and short
       stalls. Network games always use original timing. */
    return in_game && !rgb555 && directHUD && (!rateMode || !single_player()) &&
           bits==16 && width==hw && height==hh && rp==11 && gp==5 && bp==0;
}
static int mode_for_width(int w){
    for(int i=0;i<modeCount;i++)if(nodes[i][1]==w)return i;
    return defaultMode;
}
static void read_selection(void){
    char value[16];
    /* Preserve the live F8 and F11 preferences even on read-only media.
       A missing width on one device need not erase it on another. */
    if(!settingsRead && ini[0]){
        settingsRead=1;
        preferredWidth=GetPrivateProfileIntA("Video","Width",W,ini);
        gameSync=GetPrivateProfileStringA("Video","VSync","",value,sizeof(value),ini)==1 &&
                 value[0]=='1';
        logtxt(gameSync?"Gameplay VSync: On\r\n":"Gameplay VSync: Off\r\n");
        configuredHUD=GetPrivateProfileIntA("Video","DirectHUD",1,ini)!=0;
        if(GetPrivateProfileStringA("Video","FrameRate","",value,sizeof(value),ini)){
            for(U i=1;i<4;i++)if(!lstrcmpiA(value,rates[i])){rateMode=i;break;}
        }
    }
    directHUD=configuredHUD;
    saved=selected=mode_for_width(preferredWidth);
}
/* Commit only a gameplay mode that produced a frame and returned from swap. */
static void save_selection(void){
    if(!in_game || selected==saved || !ini[0])return;
    preferredWidth=width;
    if(WritePrivateProfileStringA("Video","Width",widths[selected],ini)){
        saved=selected;logtxt("Saved gameplay width ");number(width);logtxt("\r\n");
    }else logtxt("Could not save the game INI. Keeping selection for this session.\r\n");
}
API int FxSavedMode(void){return *(Byte*)PTR(0x4caa94);}
API void FxLoadMode(const Byte *original){
    (void)original;
    *(Byte*)PTR(0x5f3ac0)=(Byte)selected;
}
API void FxPicker(void){
    GAME(0x46c9a0,VoidFn)();
    /* Seed the cursor immediately. A skipped redraw can otherwise leave
       the original -1 sentinel live when Enter follows F11. */
    if(NUM(0x657c50)==NUM(0x657c5c) && *(Byte*)PTR(0x672a78))
        *(short*)PTR(0x672514)=(short)selected;
}
static void dimensions(int index){
    int w=index<0?W:nodes[index][1],h=index<0?H:nodes[index][2];
    NUM(0x5f5560)=w;NUM(0x5f5564)=h;NUM(0x5f5558)=16;
    *(Byte*)PTR(0x5f3ab8)=2;NUM(0x5f3ab4)=w*2;NUM(0x5f3abc)=w;
    NUM(0x736cc0)=0x111;
    NUM(0x57fd60)=3;NUM(0x57fb10)=11;NUM(0x57fd28)=2;
    NUM(0x57ff70)=5;NUM(0x57ff68)=3;NUM(0x57fd24)=0;
}
static void copy_page(int intro);
static void video_save(void){
    videoPreference=videoDriver;
    if(!ini[0] || !WritePrivateProfileStringA("Video","Renderer",video_name(videoDriver),ini))
        logtxt("Could not save renderer. Keeping selection for this session.\r\n");
}
/* All candidates must own the same window, at the same fixed menu size.
   Validate access to its back page before committing the choice. */
static int video_try(int id){
    if(!(videoMask&id))return 0;
    videoDriver=id;
    liveModes=driverModes=0;adapter=-1;adapterCount=0;
    lastTexture=lastDirect=-1;
    tryRecover=dxFault=rgb555=0;
    dimensions(-1);
    logtxt("Opening ");logtxt(video_name(id));logtxt(".\r\n");
    if(id==VIDEO_GLIDE)release_dx();
    if(start() && video_clear() && lock_back()){
        int valid=valid_back();
        /* A live handoff can present the existing menu immediately. */
        if(valid && ui && uiWords==W*H/2)copy_page(0);
        if(unlock_back() && valid && video_swap(1) && !dxFault){
            publish_modes();
            NUM(0x5f555c)=defaultMode;
            read_selection();FxLoadMode(NULL);
            logtxt("Display confirmed: ");logtxt(video_name(id));logtxt("\r\n");
            return 1;
        }
    }
    logtxt("Display rejected: ");logtxt(video_name(id));logtxt("\r\n");
    close_display();
    videoMask&=~(U)id;
    videoDriver=0;
    return 0;
}
static void video_fallback(void){
    if(video_try(VIDEO_GLIDE) || video_try(VIDEO_D3D) || video_try(VIDEO_DD))return;
    FxFatal("No working 640x480 display. Check GLIDE2X.DLL or the DirectX 6 display driver.");
}
static void video_apply_pending(void){
    if(!videoNext || !window || !active || in_game || movie || closing || desktop ||
       away || suspended || switching || drawing || hudLocked || dxFault || pending)return;
    int next=videoNext, previous=videoDriver;
    videoNext=0;
    if(!(videoMask&next))return;
    if(next==previous){video_save();return;}
    /* Only the driver is being replaced. Keep the front-end framebuffer,
       keyboard queue, native window, audio and network state alive. */
    switching=1;
    reset_motion();fpsLive=0;
    close_display();
    if(video_try(next))video_save();
    else{
        logtxt("Restoring previous renderer.\r\n");
        if(!video_try(previous) && !video_try(VIDEO_DD))video_fallback();
    }
    switching=0;
}
API void FxInit(HINSTANCE *instance){
    static WNDCLASSA wc;
    setup();
    logtxt("M17  Win32 / automatic video selection\r\n");
    wc.lpfnWndProc=proc;wc.hInstance=*instance;wc.lpszClassName=windowClass;
    if(!RegisterClassA(&wc))FxFatal("Could not register the game window class.");
    window=CreateWindowExA(WS_EX_APPWINDOW,windowClass,"Grand Theft Auto",WS_POPUP|WS_VISIBLE,
            0,0,W,H,NULL,NULL,*instance,NULL);
    if(!window)FxFatal("Could not create the game window.");
    SetForegroundWindow(window);SetFocus(window);
    switching=1;
    video_detect();
    if(!videoPreference){
        video_fallback();
        video_save();
    }else if(!video_try(videoPreference)){
        /* A temporary fallback never replaces a user's explicit choice. */
        logtxt("Saved renderer unavailable. Trying DirectDraw.\r\n");
        if(!video_try(VIDEO_DD))video_fallback();
    }
    switching=0;
}
typedef void (__cdecl *CameraFn)(int,int,int);
typedef void (__cdecl *ClipFn)(int,int,int,int);
typedef void (__cdecl *RowsFn)(void*,int,int);
typedef void (__cdecl *ScreenFn)(int,int,void*);
static int open_display(int index){
    dimensions(index);
    int w=nodes[index][1],h=nodes[index][2];
    if(!SetWindowPos(window,NULL,0,0,w,h,SWP_NOACTIVATE|SWP_NOZORDER))
        logtxt("Win32 window resize failed.\r\n");
    return start();
}
static int change_display(int index,int gameplay){
    int old=mode_for_width(width);
    if(index==old){dimensions(index);return index;}
    close_display();
    if(!open_display(index)){
        /* start() shuts the driver down on failure. Reinitialise for recovery.
           A front-end transition must succeed specifically at 640x480. */
        if(!gameplay){
            logtxt("Retrying the 640x480 menu display.\r\n");
            if(!open_display(defaultMode))FxFatal("Could not restore the 640x480 menu display.");
        }else{
            logtxt("Gameplay mode rejected. Restoring previous display mode.\r\n");
            index=old;
            if(!open_display(index)){
                if(index==defaultMode || !open_display(defaultMode))
                    FxFatal("Unable to reopen the display. For diagnostics set LogFile=1 under [General] in the game INI.");
                index=defaultMode;
            }
        }
    }
    video_clear();
    return index;
}
API int FxMode(int mode){
    reset_motion();
    report_motion();
    setup();pump();
    /* A network game can end while the player is on the desktop.
       Reacquire the card before a mode transition needs its buffers. */
    if(suspended)handle_focus(1);
    if(!active)FxFatal("The display is unavailable. For diagnostics set LogFile=1 under [General] in the game INI.");
    pending=0;
    check_surfaces();
    release_movie();
    NUM(0x4bfc28)=NUM(0x4bfc2c)=NUM(0x4bfc30)=0;
    in_game=(mode>=0);
    int index=defaultMode;
    if(in_game){
        index=selected;
        for(int i=0;i<modeCount;i++)if(nodes[i][0]==mode){index=i;break;}
    }
    int previous=mode_for_width(width);
    index=change_display(index,in_game);
    lastDirect=-1;
    if(mode==-2 || use_direct_hud())release_ui();
    else if(!prepare_ui()){
        /* Drop the old allocation before trying the new size. If Windows
           cannot supply it, reopen the previous mode, then try 512x384.
           The menu always requires its own fixed 640x480 geometry. */
        if(!in_game)FxFatal("Not enough memory for the 640x480 menu.");
        logtxt("Not enough RAM for requested mode. Restoring gameplay display.\r\n");
        index=change_display(previous,1);
        if(!prepare_ui()){
            index=change_display(0,1);
            if(!prepare_ui())FxFatal("Not enough memory for the game display.");
        }
    }
    if(in_game)selected=index;
    /* The game getter always describes gameplay, even while the screen
       is temporarily at the intro or front-end resolution. */
    FxLoadMode(NULL);
    if(mode==-2){
        movie=VirtualAlloc(NULL,H*sizeof(*movie),MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
        /* London needs an indexed page between dirty rectangle updates.
           No full-colour menu or HUD allocation survives into the intro. */
        if(!movie || (MOVIE_CANVAS && !prepare_surface(W*H/4,0))){
            release_movie();
            /* All three callers test this flag and jump to SmackClose
               before dereferencing the descriptor. The menu still runs. */
            NUM(0x4bfc28)=1;
            logtxt("Intro skipped: no memory for the movie buffer.\r\n");
            return 0;
        }
        /* SmackToBuffer reads three fields from this descriptor. The original
           loop specifies a 20-line offset into an 8-bit scratch surface. */
        movieInfo[0x1a0/4]=(U)(uintptr_t)movie;
        movieInfo[0x1b4/4]=H;movieInfo[0x1c8/4]=W;
        NUM(0x4bfc30)=(int)(uintptr_t)movieInfo;
        movieTop=(H-2*200)/2;
        movieFrames=0;logtxt("Intro.\r\n");
        return 1;
    }
    /* Always invalidate the sparse HUD spans, even at 640 -> 640.
       The previous owner may have painted any pixel of the surface. */
    spansValid=0;
    if(ui)arm_edges(ui,uiWords);
    GAME(0x465a80,CameraFn)(NUM(0x657c50),width,height);
    GAME(0x4a7e6b,ClipFn)(0,0,width-1,height-1);
    /* A null destination also needs a zero step, so every row is null. */
    GAME(0x4a7eba,RowsFn)(ui,ui?width*2:0,height);
    GAME(0x4267f0,ScreenFn)(width,height,ui);
    NUM(0x737034)=(int)(uintptr_t)ui;
    boundRows=ui?height:0;
    for(U i=0;i<uiWords;i++)ui[i]=0;
    if(mode==-1){
        if(softStore)sw_pools();
        menuFrames=0;logtxt("Menu.\r\n");
    }else{
        /* A different level can reuse the same physical artwork addresses. */
        if(uploads && !pools_init())FxFatal("Unable to reset the video texture pools.");
        triangles=uploads=drops=0;first=1;
        logtxt("Gameplay. ");logtxt(modes[index].label);logtxt("\r\n");
    }
    return 1;
}
/* Copy complete RGB565 frames with 32-bit PCI writes, respecting hardware
   pitch. No driver pointer survives an unlock or a swap. */
static void copy_page(int intro){
    for(int y=0;y<H;y++){
        volatile U *out=(volatile U*)((Byte*)lfb.ptr+y*lfb.pitch);
        if(intro){
            if(y<movieTop || y>=H-movieTop){
                for(int i=0;i<W/2;i++)out[i]=0;
                continue;
            }
            int row=(y-movieTop)/2;
            const Byte *in=MOVIE_CANVAS?(const Byte*)ui+W*(120+row)+160:movie[20+row];
            for(int i=0;i<W/2;i++)out[i]=movieColors[in[i]];
        }else if(rgb555){
            const Pixel *in=(Pixel*)ui+y*W;
            for(int i=0;i<W/2;i++)
                out[i]=to555(in[i*2])|((U)to555(in[i*2+1])<<16);
        }else{
            /* Sequential PCI writes only. Leave pitch padding alone. */
            const U *in=ui+y*(W/2);
            U n=W/2;
            __asm__ volatile("rep movsl" : "+S"(in), "+D"(out), "+c"(n) : : "memory");
        }
    }
}
static void page(int intro){
    if(!active || width!=W || height!=H)FxFatal("Invalid menu dimensions.");
    if(!lock_back()){
        if(dxFault)return;
        FxFatal("Display write lock failed.");
    }
    int valid=valid_back();
    if(valid)copy_page(intro);
    if(!unlock_back()){
        if(dxFault)return;
        FxFatal("Display write unlock failed.");
    }
    if(!valid)FxFatal("Invalid display back buffer.");
    video_swap(1);
}
static void draw_renderer_option(void);
API void FxMenu(void){
    pump();
    if(!ui || uiWords!=W*H/2 || in_game)return;
    check_surfaces();
    draw_renderer_option();
    page(0);
    if(!menuFrames++)logtxt("First menu swap returned.\r\n");
}
API void FxPalette(const Byte *rgb){
    /* The 1997 decoder loop passes &smack->Palette (handle+6c).
       Only that exact call site supplies the enclosing header. A 320x240
       replacement can fill the display. London always uses its 200 rows. */
    if(!MOVIE_CANVAS && movie && !movieFrames && MAP_SITE==0xcc82){
        const U *header=(const U*)((uintptr_t)rgb-0x6c);
        if(header[1]==320 && header[2]==240)movieTop=0;
    }
    for(int i=0;i<256;i++,rgb+=3){
        U c=((U)(rgb[0]&248)<<8)|((U)(rgb[1]&252)<<3)|(rgb[2]>>3);
        if(rgb555)c=to555((Pixel)c);
        movieColors[i]=c|(c<<16);
    }
}
/* Original cdecl callers remove their own rectangle arguments. The frame
   is presented in full once per decoded image, independent of dirty rects. */
API void FxMovieRect(void){}
API int FxMovieFrame(void){
    if(!movie)return 1;
    page(1);
    if(!movieFrames++)logtxt("First intro swap returned.\r\n");
    return FxKey();
}
API void FxMovieClear(void){video_clear();}
API void FxMovieEnd(void){
    video_swap(1);
    release_movie();
    logtxt("Intro frames ");number(movieFrames);logtxt("\r\n");
}
