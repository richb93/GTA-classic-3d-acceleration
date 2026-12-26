/* DirectX 6 exclusive display. No desktop surface is retained across
   minimisation, a DirectPlay prompt or a display-mode change. */
static IDirect3D3 *d3;
static IDirectDrawSurface4 *primary;
static HWND owner;
static int exclusive, modeSet, attached, backLocked, asyncFlip;
static int adapter=-1, adapterCount;
static GUID alternatives[8];
static U driverModes;

static void dx_hex(U n){
    char text[11]="0x00000000";
    for(int i=9;i>=2;i--){text[i]="0123456789ABCDEF"[n&15];n>>=4;}
    logtxt(text);
}
static void dx_report(const char *where,HRESULT hr){
    logtxt("DirectX ");logtxt(where);logtxt(" failed ");dx_hex((U)hr);logtxt(".\r\n");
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
static BOOL CALLBACK dx_enum(GUID *id,LPSTR desc,LPSTR name,LPVOID context){
    (void)context;(void)name;
    if(id && adapterCount<8){
        alternatives[adapterCount++]=*id;
        logtxt("Secondary display ");number(adapterCount);logtxt(" ");
        if(desc)logtxt(desc);
        logtxt("\r\n");
    }
    return adapterCount<8;
}
static inline Pixel to555(Pixel p){return (Pixel)(((p>>1)&0x7fe0)|(p&31));}
static void dx_close(void){
    int wasSwitching=switching;
    switching=1;
    if(backLocked){
        backLocked=0;
        IDirectDrawSurface4_Unlock(back,NULL);
        lfb.ptr=NULL;lfb.pitch=0;
    }
    if(dev){
        dx_end();
        dx_draw_free();
        if(attached)IDirect3DDevice3_DeleteViewport(dev,viewport);
    }
    attached=0;
    if(viewport){IDirect3DViewport3_Release(viewport);viewport=NULL;}
    if(dev){IDirect3DDevice3_Release(dev);dev=NULL;}
    if(d3){IDirect3D3_Release(d3);d3=NULL;}
    if(back){IDirectDrawSurface4_Release(back);back=NULL;}
    if(primary){IDirectDrawSurface4_Release(primary);primary=NULL;}
    if(dd){
        if(modeSet)IDirectDraw4_RestoreDisplayMode(dd);
        if(exclusive)IDirectDraw4_SetCooperativeLevel(dd,owner,DDSCL_NORMAL);
        IDirectDraw4_Release(dd);dd=NULL;
    }
    modeSet=exclusive=dxFault=0;
    pending=active=0;
    switching=wasSwitching;
}
#define DX_CALL(label,expr) do{hr=(expr);if(FAILED(hr)){dx_fail(label,hr);return 0;}}while(0)
static int dx_try(HWND hwnd,int index){
    HRESULT hr;
    IDirectDraw *firstDD=NULL;
    D3DDEVICEDESC sw={0};
    D3DVIEWPORT2 vp={0};
    DDSURFACEDESC2 chain={0};
    DDSCAPS2 want={0};
    DDPIXELFORMAT pf={0};
    owner=hwnd;
    dxFault=0;asyncFlip=1;
    logtxt("DirectDraw adapter ");number(index);logtxt(" at ");number(hw);logtxt(" x ");number(hh);logtxt(".\r\n");
    DX_CALL("DirectDrawCreate",ddCreate(index?&alternatives[index-1]:NULL,&firstDD,NULL));
    hr=IDirectDraw_QueryInterface(firstDD,&IID_IDirectDraw4,(void**)&dd);
    IDirectDraw_Release(firstDD);
    DX_CALL("IDirectDraw4",hr);
    /* Preserve the game thread's x87 control word, including during
       Direct3D calls between the game's own projection calculations. */
    DWORD level=DDSCL_EXCLUSIVE|DDSCL_FULLSCREEN|DDSCL_ALLOWREBOOT|DDSCL_FPUPRESERVE;
    DX_CALL("exclusive mode",IDirectDraw4_SetCooperativeLevel(dd,hwnd,level));
    exclusive=1;
    if(adapter<0){
        driverModes=0;
        hr=IDirectDraw4_EnumDisplayModes(dd,0,NULL,NULL,dx_mode);
        if(FAILED(hr)){driverModes=0;dx_report("EnumDisplayModes",hr);}
    }
    DX_CALL("SetDisplayMode",IDirectDraw4_SetDisplayMode(dd,hw,hh,16,0,0));
    modeSet=1;
    chain.dwSize=sizeof(chain);
    chain.dwFlags=DDSD_CAPS|DDSD_BACKBUFFERCOUNT;
    chain.dwBackBufferCount=1;
    chain.ddsCaps.dwCaps=DDSCAPS_PRIMARYSURFACE|DDSCAPS_FLIP|DDSCAPS_COMPLEX|
                         DDSCAPS_3DDEVICE|DDSCAPS_VIDEOMEMORY;
    DX_CALL("display chain",IDirectDraw4_CreateSurface(dd,&chain,&primary,NULL));
    want.dwCaps=DDSCAPS_BACKBUFFER;
    DX_CALL("back buffer",IDirectDrawSurface4_GetAttachedSurface(primary,&want,&back));
    pf.dwSize=sizeof(pf);
    DX_CALL("GetPixelFormat",IDirectDrawSurface4_GetPixelFormat(back,&pf));
    int fmt=format16(&pf);
    if(!fmt){logtxt("Display needs RGB565 or XRGB1555.\r\n");return 0;}
    rgb555=fmt==555;
    logtxt(rgb555?"Display RGB555.\r\n":"Display RGB565.\r\n");
    DX_CALL("IDirect3D3",IDirectDraw4_QueryInterface(dd,&IID_IDirect3D3,(void**)&d3));
    DX_CALL("hardware device",IDirect3D3_CreateDevice(d3,&IID_IDirect3DHALDevice,back,&dev,NULL));
    __builtin_memset(&caps3d,0,sizeof(caps3d));
    sw.dwSize=caps3d.dwSize=sizeof(caps3d);
    DX_CALL("GetCaps",IDirect3DDevice3_GetCaps(dev,&caps3d,&sw));
    DX_CALL("CreateViewport",IDirect3D3_CreateViewport(d3,&viewport,NULL));
    DX_CALL("AddViewport",IDirect3DDevice3_AddViewport(dev,viewport));
    attached=1;
    vp.dwSize=sizeof(vp);vp.dwWidth=hw;vp.dwHeight=hh;
    vp.dvClipX=-1;vp.dvClipY=1;vp.dvClipWidth=vp.dvClipHeight=2;
    vp.dvMinZ=0;vp.dvMaxZ=1;
    DX_CALL("SetViewport2",IDirect3DViewport3_SetViewport2(viewport,&vp));
    DX_CALL("SetCurrentViewport",IDirect3DDevice3_SetCurrentViewport(dev,viewport));
    if(!dx_draw_init() || !pools_init() || dxFault)return 0;
    if(adapter<0){adapter=index;liveModes=driverModes|2;}
    return 1;
}
#undef DX_CALL
static int dx_open(HWND hwnd){
    int wasSwitching=switching;
    switching=1;
    int ok=dx_try(hwnd,adapter<0?0:adapter);
    if(!ok){
        dx_close();
        /* Search for add-in boards only on first launch. A rejected F11
           mode must fall back on the same adapter that opened the menu. */
        if(adapter<0){
            adapterCount=0;
            if(ddEnumerate)ddEnumerate(dx_enum,NULL);
            for(int i=1;i<=adapterCount;i++){
                ok=dx_try(hwnd,i);
                if(ok)break;
                dx_close();
            }
        }
    }
    switching=wasSwitching;
    return ok;
}
static int dx_clear(void){
    if(dxFault || !dev || !dx_end())return 0;
    D3DRECT rect;
    rect.x1=rect.y1=0;rect.x2=hw;rect.y2=hh;
    HRESULT hr=IDirect3DViewport3_Clear2(viewport,1,&rect,D3DCLEAR_TARGET,0,1.0f,0);
    if(FAILED(hr)){
        if(hr==DDERR_SURFACELOST){dx_fail("Clear2",hr);return 0;}
        DDBLTFX fill={0};fill.dwSize=sizeof(fill);
        hr=IDirectDrawSurface4_Blt(back,NULL,NULL,NULL,DDBLT_WAIT|DDBLT_COLORFILL,&fill);
        if(FAILED(hr)){dx_fail("back buffer clear",hr);return 0;}
    }
    return 1;
}
static int dx_swap(int sync){
    if(dxFault || !primary || backLocked || !dx_end())return 0;
    DWORD flags=DDFLIP_WAIT;
    if(!sync && asyncFlip)flags|=DDFLIP_NOVSYNC;
    HRESULT hr=IDirectDrawSurface4_Flip(primary,NULL,flags);
    if(FAILED(hr) && (flags&DDFLIP_NOVSYNC) && hr!=DDERR_SURFACELOST){
        asyncFlip=0;
        hr=IDirectDrawSurface4_Flip(primary,NULL,DDFLIP_WAIT);
        if(SUCCEEDED(hr))logtxt("Driver requires synchronised flips.\r\n");
    }
    if(FAILED(hr)){dx_fail("Flip",hr);return 0;}
    tryRecover=0;
    return 1;
}
static int dx_lock(void){
    if(dxFault || !back || backLocked || !dx_end())return 0;
    DDSURFACEDESC2 d={0};
    d.dwSize=sizeof(d);
    HRESULT hr=IDirectDrawSurface4_Lock(back,NULL,&d,DDLOCK_WAIT|DDLOCK_WRITEONLY,NULL);
    if(hr==DDERR_INVALIDPARAMS || hr==DDERR_UNSUPPORTED){
        d.dwSize=sizeof(d);
        hr=IDirectDrawSurface4_Lock(back,NULL,&d,DDLOCK_WAIT,NULL);
    }
    if(FAILED(hr)){dx_fail("Lock",hr);return 0;}
    if(((d.dwFlags&DDSD_WIDTH) && d.dwWidth<(DWORD)hw) ||
       ((d.dwFlags&DDSD_HEIGHT) && d.dwHeight<(DWORD)hh)){
        IDirectDrawSurface4_Unlock(back,NULL);
        dx_fail("Short back buffer",DDERR_INVALIDPARAMS);
        return 0;
    }
    lfb.ptr=d.lpSurface;lfb.pitch=d.lPitch;
    backLocked=1;
    return 1;
}
static int dx_valid(void){
    uintptr_t p=(uintptr_t)lfb.ptr;
    int step=lfb.pitch;
    return p && step>=hw*2 && step<=32768 && !((p|step)&1) &&
           p<=UINTPTR_MAX-(U)(step*hh-1);
}
static int dx_unlock(void){
    if(!backLocked)return 0;
    lfb.ptr=NULL;lfb.pitch=0;backLocked=0;
    HRESULT hr=IDirectDrawSurface4_Unlock(back,NULL);
    if(FAILED(hr)){dx_fail("Unlock",hr);return 0;}
    return 1;
}
