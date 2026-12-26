/* DirectDraw 4 display for the software renderer. All drawing, including
   the game's direct HUD, targets one packed RGB565 image. Only presentation
   locks a Windows surface. No video address survives an Unlock or Flip. */
#ifdef GTA_SHARED
/* The two DirectX backends cannot own a display at the same time.
   Use the same mode callback, ownership flags and error handling. */
static int video555;
#else
static IDirectDrawSurface4 *primary;
static HWND owner;
static int exclusive, modeSet, backLocked, asyncFlip, video555;
static U liveModes, driverModes;
static int tryRecover;
#endif
static DWORD copyFlags;
static int waitForBlank;
enum { DD_BORDER=4096 };
#ifdef CPU_DRAW
_Static_assert(DD_BORDER==GUARD_WORDS*sizeof(U),"screen edge page mismatch");
#endif

#ifndef GTA_SHARED
static void dx_hex(U n){
    char text[11]="0x00000000";
    for(int i=9;i>=2;i--){text[i]="0123456789ABCDEF"[n&15];n>>=4;}
    logtxt(text);
}
static void dx_report(const char *where,HRESULT hr){
    logtxt("DirectDraw ");logtxt(where);logtxt(" failed ");dx_hex((U)hr);logtxt(".\r\n");
}
static void dx_fail(const char *where,HRESULT hr){
    if(!dxFault)dx_report(where,hr);
    dxFault=1;
}
static int format16(const DDPIXELFORMAT *f){
    if(!(f->dwFlags&DDPF_RGB) || f->dwRGBBitCount!=16 || f->dwBBitMask!=31)return 0;
    if(f->dwRBitMask==0xf800 && f->dwGBitMask==0x7e0)return 565;
    if(f->dwRBitMask==0x7c00 && f->dwGBitMask==0x3e0)return 555;
    return 0;
}
static HRESULT CALLBACK dx_mode(DDSURFACEDESC2 *s,void *context){
    (void)context;
    if(format16(&s->ddpfPixelFormat)){
        U w=s->dwWidth,h=s->dwHeight;
        if(w==512 && h==384)driverModes|=1;
        if(w==640 && h==480)driverModes|=2;
        if(w==800 && h==600)driverModes|=4;
        if(w==1024 && h==768)driverModes|=8;
    }
    return DDENUMRET_OK;
}
static inline Pixel to555(Pixel p){return (Pixel)(((p>>1)&0x7fe0)|(p&31));}
#endif
static void dx_close(void){
    int wasSwitching=switching;
    switching=1;
    lfb.ptr=NULL;lfb.pitch=0;backLocked=0;
    if(softScreen){
        dx_draw_free();
        VirtualFree((unsigned char*)softScreen-DD_BORDER,0,MEM_RELEASE);
        softScreen=NULL;
    }
    if(back){IDirectDrawSurface4_Release(back);back=NULL;}
    if(primary){IDirectDrawSurface4_Release(primary);primary=NULL;}
    if(dd){
        if(modeSet)IDirectDraw4_RestoreDisplayMode(dd);
        if(exclusive)IDirectDraw4_SetCooperativeLevel(dd,owner,DDSCL_NORMAL);
        IDirectDraw4_Release(dd);dd=NULL;
    }
    modeSet=exclusive=dxFault=video555=0;
    pending=active=0;
    switching=wasSwitching;
}
#define DX_CALL(label,expr) do{hr=(expr);if(FAILED(hr)){dx_fail(label,hr);return 0;}}while(0)
static int dx_try(HWND hwnd){
    HRESULT hr;
    IDirectDraw *firstDD=NULL;
    DDSURFACEDESC2 chain={0};
    DDSCAPS2 want={0};
    DDPIXELFORMAT pf={0};
    owner=hwnd;
    dxFault=rgb555=0;asyncFlip=1;
    copyFlags=DDLOCK_WAIT|DDLOCK_WRITEONLY;
    waitForBlank=1;
    if(hw<1 || (hw&1) || hw>1024 || hh<1 || hh>768){
        dx_fail("software screen dimensions",DDERR_INVALIDPARAMS);
        return 0;
    }
    logtxt("Primary DirectDraw display at ");number(hw);logtxt(" x ");number(hh);logtxt(".\r\n");
    DX_CALL("DirectDrawCreate",DirectDrawCreate(NULL,&firstDD,NULL));
    hr=IDirectDraw_QueryInterface(firstDD,&IID_IDirectDraw4,(void**)&dd);
    IDirectDraw_Release(firstDD);
    DX_CALL("IDirectDraw4",hr);
    DWORD level=DDSCL_EXCLUSIVE|DDSCL_FULLSCREEN|DDSCL_ALLOWREBOOT|DDSCL_FPUPRESERVE;
    DX_CALL("exclusive mode",IDirectDraw4_SetCooperativeLevel(dd,hwnd,level));
    exclusive=1;
    if(!liveModes){
        driverModes=0;
        hr=IDirectDraw4_EnumDisplayModes(dd,0,NULL,NULL,dx_mode);
        if(FAILED(hr)){driverModes=0;dx_report("EnumDisplayModes",hr);}
    }
    DX_CALL("SetDisplayMode",IDirectDraw4_SetDisplayMode(dd,hw,hh,16,0,0));
    modeSet=1;
    chain.dwSize=sizeof(chain);
    chain.dwFlags=DDSD_CAPS|DDSD_BACKBUFFERCOUNT;
    chain.dwBackBufferCount=1;
    chain.ddsCaps.dwCaps=DDSCAPS_PRIMARYSURFACE|DDSCAPS_FLIP|DDSCAPS_COMPLEX|DDSCAPS_VIDEOMEMORY;
    hr=IDirectDraw4_CreateSurface(dd,&chain,&primary,NULL);
    if(hr==DDERR_OUTOFVIDEOMEMORY){
        /* A 1 MiB 2D card may have room for one 16-bit page at this mode.
           We already draw a complete frame in RAM. Update the visible
           page directly only when the normal flipping pair cannot fit. */
        DDSURFACEDESC2 page={0};
        page.dwSize=sizeof(page);
        page.dwFlags=DDSD_CAPS;
        page.ddsCaps.dwCaps=DDSCAPS_PRIMARYSURFACE;
        primary=NULL;
        DX_CALL("single display page",IDirectDraw4_CreateSurface(dd,&page,&primary,NULL));
        logtxt("Not enough video RAM for two pages. Copying directly to the visible page.\r\n");
    }else{
        if(FAILED(hr)){dx_fail("display chain",hr);return 0;}
        want.dwCaps=DDSCAPS_BACKBUFFER;
        DX_CALL("back buffer",IDirectDrawSurface4_GetAttachedSurface(primary,&want,&back));
    }
    pf.dwSize=sizeof(pf);
    IDirectDrawSurface4 *target=back?back:primary;
    DX_CALL("GetPixelFormat",IDirectDrawSurface4_GetPixelFormat(target,&pf));
    int fmt=format16(&pf);
    if(!fmt){dx_fail("expected RGB565 or RGB555",DDERR_INVALIDPIXELFORMAT);return 0;}
    /* The shared CPU drawing routines always see the same format. */
    video555=fmt==555;
    logtxt(video555?"Software RGB565 to display RGB555.\r\n":"Software RGB565.\r\n");
    softScreen=VirtualAlloc(NULL,(U)(hw*hh)*sizeof(*softScreen)+2*DD_BORDER,
                            MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
    if(!softScreen){dx_fail("software screen allocation",DDERR_OUTOFMEMORY);return 0;}
    softScreen+=DD_BORDER/sizeof(*softScreen);
#ifdef CPU_DRAW
    arm_edges((U*)softScreen,(U)(hw*hh)/2);
#endif
    if(!dx_draw_init() || !pools_init() || dxFault)return 0;
    if(!liveModes)liveModes=driverModes|2;
    return 1;
}
#undef DX_CALL
static int dx_open(HWND hwnd){
    int wasSwitching=switching;
    switching=1;
    int ok=dx_try(hwnd);
    if(!ok)dx_close();
    switching=wasSwitching;
    return ok;
}
static int lock_back(void){
    if(dxFault || !softScreen || backLocked || !dx_end())return 0;
    lfb.ptr=softScreen;lfb.pitch=2*hw;
    backLocked=1;
    return 1;
}
static int valid_back(void){
    return backLocked && softScreen && lfb.ptr==softScreen && lfb.pitch==2*hw;
}
static int unlock_back(void){
    if(!backLocked)return 0;
    lfb.ptr=NULL;lfb.pitch=0;backLocked=0;
    return 1;
}
static int dx_clear(void){
    if(dxFault || !softScreen || backLocked || !dx_end())return 0;
    Pixel *dst=softScreen;
    U words=(U)(hw*hh)/2;
    __asm__ volatile("rep stosl" : "+D"(dst),"+c"(words) : "a"(0u) : "memory");
    return 1;
}
static inline U pair555(const Pixel *src){
    U pair;
    __builtin_memcpy(&pair,src,sizeof(pair));
    return ((pair>>1)&0x7fe07fe0u)|(pair&0x001f001fu);
}
static inline void copy555(Pixel *dst,const Pixel *src,U pixels){
    /* Halfword-aligned drivers only need one narrow write at each
       edge. All middle writes are dwords, with no read from VRAM. */
    if((uintptr_t)dst&2){
        *(volatile Pixel*)dst++=to555(*src++);
        --pixels;
    }
    volatile U *out=(volatile U*)dst;
    while(pixels>=8){
        out[0]=pair555(src);
        out[1]=pair555(src+2);
        out[2]=pair555(src+4);
        out[3]=pair555(src+6);
        pixels-=8;src+=8;out+=4;
    }
    while(pixels>=2){
        *out++=pair555(src);
        src+=2;pixels-=2;
    }
    if(pixels)*(volatile Pixel*)out=to555(*src);
}
static int copy_display(const DDSURFACEDESC2 *d){
    uintptr_t p=(uintptr_t)d->lpSurface;
    int pitch=d->lPitch;
    if(!p || pitch<2*hw || pitch>32768 || ((p|pitch)&1) ||
       p>UINTPTR_MAX-(U)(pitch*hh-1) ||
       ((d->dwFlags&DDSD_WIDTH) && d->dwWidth!=(U)hw) ||
       ((d->dwFlags&DDSD_HEIGHT) && d->dwHeight!=(U)hh))return 0;
    const Pixel *src=softScreen;
    U width=(U)hw,rows=(U)hh;
    if(pitch==2*hw){
        Pixel *dst=(Pixel*)p;
        if(video555)copy555(dst,src,width*rows);
        else{
            U words=width*rows/2;
            __asm__ volatile("rep movsl" : "+S"(src),"+D"(dst),"+c"(words) : : "memory");
        }
        return 1;
    }
    for(U y=0;y<rows;y++,p+=(U)pitch){
        Pixel *dst=(Pixel*)p;
        if(!video555){
            U words=width/2;
            __asm__ volatile("rep movsl" : "+S"(src),"+D"(dst),"+c"(words) : : "memory");
        }else{
            copy555(dst,src,width);
            src+=width;
        }
    }
    return 1;
}
/* Queue recovery for the shared main-thread pump. The original scene
   and HUD must finish before a lost display chain can be released. */
static int dx_swap(int sync){
    if(dxFault || !primary || !softScreen || backLocked || !dx_end())return 0;
#ifdef CPU_DRAW
    check_edges((U*)softScreen,(U)(hw*hh)/2,8,"software display");
    if(guardFaults&8){dx_fail("screen guard",DDERR_INVALIDPARAMS);return 0;}
#endif
    /* A low-memory card can have just one visible page. There is
       no Flip in that case. Start the copy at vertical blank where
       supported, always before taking the hardware lock. */
    if(!back && sync && waitForBlank){
        HRESULT wait=IDirectDraw4_WaitForVerticalBlank(dd,DDWAITVB_BLOCKBEGIN,NULL);
        if(FAILED(wait)){
            if(wait==DDERR_SURFACELOST){dx_fail("WaitForVerticalBlank",wait);return 0;}
            waitForBlank=0;
            logtxt("Driver cannot wait for vertical blank. Continuing single-page copies.\r\n");
        }
    }
    IDirectDrawSurface4 *target=back?back:primary;
    DDSURFACEDESC2 d={0};
    d.dwSize=sizeof(d);
    HRESULT hr=IDirectDrawSurface4_Lock(target,NULL,&d,copyFlags,NULL);
    if((copyFlags&DDLOCK_WRITEONLY) && (hr==DDERR_INVALIDPARAMS || hr==DDERR_UNSUPPORTED)){
        copyFlags=DDLOCK_WAIT;
        memset(&d,0,sizeof(d));
        d.dwSize=sizeof(d);
        hr=IDirectDrawSurface4_Lock(target,NULL,&d,copyFlags,NULL);
    }
    if(FAILED(hr)){dx_fail("Lock",hr);return 0;}
    int valid=copy_display(&d);
    hr=IDirectDrawSurface4_Unlock(target,NULL);
    if(FAILED(hr)){dx_fail("Unlock",hr);return 0;}
    if(!valid){dx_fail("invalid surface mapping",DDERR_INVALIDPARAMS);return 0;}
    if(!back){tryRecover=0;return 1;}
    DWORD flags=DDFLIP_WAIT;
    if(!sync && asyncFlip)flags|=DDFLIP_NOVSYNC;
    hr=IDirectDrawSurface4_Flip(primary,NULL,flags);
    if(FAILED(hr) && (flags&DDFLIP_NOVSYNC) && hr!=DDERR_SURFACELOST){
        asyncFlip=0;
        hr=IDirectDrawSurface4_Flip(primary,NULL,DDFLIP_WAIT);
        if(SUCCEEDED(hr))logtxt("Driver requires synchronised flips.\r\n");
    }
    if(FAILED(hr)){dx_fail("Flip",hr);return 0;}
    tryRecover=0;
    return 1;
}
