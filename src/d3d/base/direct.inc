/* DOS GTAFX uses an upper-left, write-only RGB565 lock for its 2D
   gameplay passes. Here the Windows display driver owns the mapping.
   It can change both the address and stride even within a frame. */
static void unlock_hud(void){
    uintptr_t *rows=(uintptr_t*)PTR(0x5f3ac8);
    for(int y=0;y<height;y++)rows[y]=0;
    NUM(0x57fae4)=NUM(0x4bfa98)=NUM(0x737034)=0;
    NUM(0x5f3ab4)=width*2;NUM(0x5f3abc)=width;
    hudLocked=0;
    if(!unlock_back() && !dxFault)FxFatal("Could not release video HUD write lock.");
}
static void lock_hud(void){
    if(lock_back()){
        if(valid_back()){
            uintptr_t p=(uintptr_t)lfb.ptr;
            int step=lfb.pitch;
            NUM(0x5f3ab4)=step;NUM(0x5f3abc)=step/2;
            NUM(0x57fae4)=NUM(0x4bfa98)=NUM(0x737034)=(int)p;
            uintptr_t *rows=(uintptr_t*)PTR(0x5f3ac8);
            for(int y=0;y<height;y++,p+=step)rows[y]=p;
            hudLocked=1;
            return;
        }
        if(!unlock_back() && !dxFault)FxFatal("Could not release invalid video HUD mapping.");
    }
    /* The first lock or a relock after a marker failed. Keep all
       previously drawn pixels on the card. Draw just the remaining HUD
       into transparent RAM, then run the ordinary video compositor once.
       Never restart the native HUD or return to it with invalid rows. */
    if(!dxFault){
        directHUD=0;
        logtxt("HUD: using a buffered HUD for this session.\r\n");
    }
    if(!prepare_ui())FxFatal("video HUD lock failed and no RAM is available for the HUD.");
    bind_ui();
}
static void draw_direct(int skip){
    /* Same dispatch and countdown as the three native frame wrappers.
       FxDraw already returned early on the no-draw branches. No lock
       for the optional object pass, the scene or a suppressed HUD. */
    if(skip==1)--NUM(0x5f3a94);
    if(NUM(0x6552b0))GAME(0x40fff0,VoidFn)();
    GAME(0x428b40,VoidFn)();
    if(!NUM(0x655074)){
        lock_hud();
        GAME(0x46dbb0,VoidFn)();
    }
    if(skip==1)NUM(0x5f3a94)=4;
}
