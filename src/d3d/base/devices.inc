/* Optional Win32 drivers. No DirectX import in the EXE, so machines
   without DirectDraw 4 can still play on a Glide card. */
static HMODULE dxLibrary;
static __typeof__(&DirectDrawCreate) ddCreate;
static __typeof__(&DirectDrawEnumerateA) ddEnumerate;

static void release_dx(void){
    HMODULE lib=dxLibrary;
    ddCreate=NULL;ddEnumerate=NULL;dxLibrary=NULL;
    if(lib)FreeLibrary(lib);
}
static int load_dx(void){
    if(ddCreate)return 1;
    dxLibrary=LoadLibraryA("DDRAW.DLL");
    if(!dxLibrary){logtxt("Cannot load DDRAW.DLL.\r\n");return 0;}
    ddCreate=(__typeof__(ddCreate))(uintptr_t)GetProcAddress(dxLibrary,"DirectDrawCreate");
    if(!ddCreate){logtxt("Missing DirectDrawCreate.\r\n");release_dx();return 0;}
    ddEnumerate=(__typeof__(ddEnumerate))(uintptr_t)GetProcAddress(dxLibrary,"DirectDrawEnumerateA");
    return 1;
}
#include "dxdevice.inc"
/* Use a common DirectDraw display owner and separate draw paths.
   The software backend also builds independently in the raster tests. */
#define DirectDrawCreate ddCreate
#define dx_draw_init sw_draw_init
#define dx_draw_free sw_draw_free
#define dx_end sw_end
#define dx_close sw_close
#define dx_try sw_try
#define dx_open sw_open
#define lock_back sw_lock
#define valid_back sw_valid
#define unlock_back sw_unlock
#define dx_clear sw_clear
#define dx_swap sw_swap
#include "dddevice.inc"
#undef dx_swap
#undef dx_clear
#undef unlock_back
#undef valid_back
#undef lock_back
#undef dx_open
#undef dx_try
#undef dx_close
#undef dx_end
#undef dx_draw_free
#undef dx_draw_init
#undef DirectDrawCreate

/* A software RGB or ramp emulation device is not the Direct3D HAL.
   Texture formats and actual video memory are checked at exclusive open. */
static HRESULT CALLBACK probe_hal(GUID *guid,LPSTR desc,LPSTR name,
                                  D3DDEVICEDESC *hwCaps,D3DDEVICEDESC *emulation,void *user){
    (void)name;(void)desc;(void)emulation;
    if(!guid || !hwCaps)return D3DENUMRET_OK;
    for(U i=0;i<sizeof(GUID);++i)
        if(((Byte*)guid)[i]!=((const Byte*)&IID_IDirect3DHALDevice)[i])return D3DENUMRET_OK;
    const D3DPRIMCAPS *tri=&hwCaps->dpcTriCaps;
    if(!(tri->dwTextureCaps&D3DPTEXTURECAPS_PERSPECTIVE) ||
       !(tri->dwAlphaCmpCaps&(D3DPCMPCAPS_GREATER|D3DPCMPCAPS_GREATEREQUAL)) ||
       (hwCaps->dwMaxTextureWidth && hwCaps->dwMaxTextureWidth<128) ||
       (hwCaps->dwMaxTextureHeight && hwCaps->dwMaxTextureHeight<128) ||
       hwCaps->dwMinTextureWidth>128 || hwCaps->dwMinTextureHeight>128)
        return D3DENUMRET_OK;
    *(int*)user=1;
    return D3DENUMRET_CANCEL;
}
static U probe_adapter(GUID *id){
    IDirectDraw *original=NULL;
    IDirectDraw4 *draw=NULL;
    IDirect3D3 *api=NULL;
    int hal=0;
    if(FAILED(ddCreate(id,&original,NULL)) || !original)return 0;
    HRESULT hr=IDirectDraw_QueryInterface(original,&IID_IDirectDraw4,(void**)&draw);
    IDirectDraw_Release(original);
    if(FAILED(hr) || !draw)return 0;
    if(SUCCEEDED(IDirectDraw4_QueryInterface(draw,&IID_IDirect3D3,(void**)&api)) && api){
        if(FAILED(IDirect3D3_EnumDevices(api,probe_hal,&hal)))hal=0;
        IDirect3D3_Release(api);
    }
    IDirectDraw4_Release(draw);
    /* The software path always draws on the primary adapter. */
    return (id?0:VIDEO_DD)|(hal?VIDEO_D3D:0);
}
static void video_detect(void){
    videoMask=glide_probe()?VIDEO_GLIDE:0;
    if(load_dx()){
        videoMask|=probe_adapter(NULL);
        if(!(videoMask&VIDEO_D3D) && ddEnumerate){
            /* Collect IDs first. Avoid re-entering a Win9x display driver
               from inside its own adapter enumeration callback. */
            adapterCount=0;
            ddEnumerate(dx_enum,NULL);
            for(int i=0;i<adapterCount && !(videoMask&VIDEO_D3D);++i)
                videoMask|=probe_adapter(&alternatives[i]);
        }
    }
    logtxt("Hardware probe. Glide ");number(!!(videoMask&VIDEO_GLIDE));
    logtxt("  Direct3D ");number(!!(videoMask&VIDEO_D3D));
    logtxt("  DirectDraw ");number(!!(videoMask&VIDEO_DD));logtxt("\r\n");
}
#define DRIVER_CALL(fn,args) (videoDriver==VIDEO_GLIDE?glide_##fn args:\
                              videoDriver==VIDEO_D3D?dx_##fn args:sw_##fn args)
static int lock_back(void){return DRIVER_CALL(lock,());}
static int valid_back(void){return DRIVER_CALL(valid,());}
static int unlock_back(void){return DRIVER_CALL(unlock,());}
static int video_clear(void){return DRIVER_CALL(clear,());}
static int video_swap(int sync){return DRIVER_CALL(swap,(sync));}
#undef DRIVER_CALL
