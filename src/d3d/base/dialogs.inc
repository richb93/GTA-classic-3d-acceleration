/* Unlike a synchronous dialog, Alt+Tab must leave a visible task that
   the player can select again. Never force GTA back into the foreground.
   Keep the game-owned mode, palette, movie page and CPU buffers intact. */
static void handle_focus(int wait){
    if(!window || desktop || switching || drawing || hudLocked)return;
    if(away && !suspended){
        if(!active)return;
        switching=suspended=1;
        release_keys();
        report_motion();reset_motion();
        logtxt("Focus lost. Returning to Windows.\r\n");
        shut();  /* release exclusive mode and discard pending frames */
        ShowWindow(window,SW_SHOWMINNOACTIVE);
        SetCursor(LoadCursorA(NULL,IDC_ARROW));
        switching=0;
    }
    if(!suspended)return;
    /* A network game must service DirectPlay on the original thread.
       Single-player waits here. The game's normal tick wait consumes
       elapsed ticks in one step. No pause flag or timer edits. */
    if(away && !wait && in_game && !single_player())return;
    while(away){
        Sleep(20);
        messages(); /* includes disk streaming, system close and quit */
    }
    switching=1;
    ShowWindow(window,SW_RESTORE);
    SetCursor(NULL);
    if(!start() && !start())
        FxFatal("Could not restore video after switching tasks. For diagnostics set LogFile=1 under [General] in the game INI.");
    video_clear();
    lastDirect=-1;
    switching=suspended=0;
    if(!in_game && width==W && height==H){
        if(movie && movieFrames)page(1);
        else if(!movie && ui && uiWords==W*H/2)page(0);
    }
    logtxt("Focus restored. Display ready.\r\n");
}

/* The original menu blanks the screen before the two synchronous provider
   operations. DirectPlay owns the prompt and its message loop. */
static int give_desktop(const char *reason){
    if(desktop || !window || !active)return 0;
    desktop=1;
    logtxt(reason);
    release_keys();
    fpsLive=0;
    reset_motion();
    int visible=IsWindowVisible(window);
    shut();
    if(visible)ShowWindow(window,SW_HIDE);
    SetCursor(LoadCursorA(NULL,IDC_ARROW));
    return visible?2:1;
}
static void take_display(int state){
    if(!state)return;
    if(!window || closing){desktop=0;return;}
    if(state==2){
        ShowWindow(window,SW_SHOW);
        SetForegroundWindow(window);
        SetFocus(window);
    }
    SetCursor(NULL);
    /* Keep the game buffers, mode, audio, DirectPlay object and session list.
       Recreate the driver context and texture pools. One retry, as on F11. */
    if(!start() && !start())
        FxFatal("Could not restore video after a Windows dialog. For diagnostics set LogFile=1 under [General] in the game INI.");
    video_clear();
    desktop=0;
    if(!in_game && !NUM(0x4bfc30) && width==W && height==H && uiWords==W*H/2)page(0);
    logtxt("Display restored after dialog.\r\n");
}
typedef int (__cdecl *FindFn)(void);
typedef int (__cdecl *CreateFn)(const char *);
typedef int (__cdecl *NoticeFn)(const char *,const char *,unsigned);
API int FxFindSessions(void){
    int state=give_desktop("DirectPlay: search sessions on desktop.\r\n");
    int result=GAME(0x466770,FindFn)();
    logtxt("DirectPlay: search returned. Sessions ");number(NUM(0x657c70));
    logtxt(result?".\r\n":". Search failed.\r\n");
    take_display(state);
    return result;
}
API int FxCreateSession(const char *name){
    int state=give_desktop("DirectPlay: host session on desktop.\r\n");
    int result=GAME(0x466900,CreateFn)(name);
    logtxt(result?"DirectPlay: host returned.\r\n":"DirectPlay: host failed.\r\n");
    take_display(state);
    return result;
}
API int FxNotice(const char *text,const char *title,unsigned flags){
    /* Preserve the CRT's dynamic user32 lookup, owner choice, buttons and
       result. Never call video from a worker thread or during shutdown. */
    int state=0,resume=0;
    if(window && !closing && GetWindowThreadProcessId(window,NULL)==GetCurrentThreadId()){
        resume=hudLocked;
        if(resume)unlock_hud();
        state=give_desktop("Runtime message on desktop.\r\n");
    }
    int result=GAME(0x4b4f00,NoticeFn)(text,title,flags);
    take_display(state);
    if(resume)lock_hud();
    return result;
}
