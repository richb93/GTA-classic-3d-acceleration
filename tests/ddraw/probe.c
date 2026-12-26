/* Small test DLL. Only the DirectDraw display backend is under test here.
   No textures, game globals or gameplay logic are required. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define DIRECTDRAW_VERSION 0x0600
#include <windows.h>
#include <initguid.h>
#include <ddraw.h>
#include <stdint.h>

#define API __declspec(dllexport)
typedef unsigned int U;
typedef unsigned short Pixel;
static struct { void *ptr; int pitch; } lfb;
static IDirectDraw4 *dd;
static IDirectDrawSurface4 *back;
static Pixel *softScreen;
static int hw,hh,active,pending,dxFault,rgb555,switching;
static int drawCalls,poolCalls,freeCalls,failAt;

void * __cdecl memset(void *dst,int value,size_t count){
    void *p=dst;
    __asm__ volatile("rep stosb":"+D"(p),"+c"(count):"a"(value):"memory");
    return dst;
}
BOOL WINAPI DllMain(HINSTANCE inst,DWORD why,LPVOID reserved){
    (void)inst;(void)why;(void)reserved;
    return TRUE;
}
static void logtxt(const char *s){(void)s;}
static void number(U n){(void)n;}
static int dx_draw_init(void){++drawCalls;return failAt!=1;}
static int dx_end(void){return 1;}
static int pools_init(void){++poolCalls;return failAt!=2;}
static void dx_draw_free(void){++freeCalls;}
#include "dddevice.inc"

API int copy_pixels(Pixel *screen,int w,int h,int mode,void *video,int pitch){
    hw=w;hh=h;video555=mode;softScreen=screen;
    DDSURFACEDESC2 d={0};
    d.lpSurface=video;d.lPitch=pitch;
    int ok=copy_display(&d);
    softScreen=NULL;
    return ok;
}
API int clear_pixels(Pixel *screen,int w,int h){
    hw=w;hh=h;softScreen=screen;
    int ok=dx_clear();
    softScreen=NULL;
    return ok;
}

/* Low bits return the mode mask. The high byte reports the outcome.
   Failure during initialisation must undo partial setup. Failure during
   presentation must queue recovery without exposing a stale video pointer. */
API int display(HWND hwnd,int w,int h,int fail){
    hw=w;hh=h;liveModes=0;tryRecover=1;rgb555=1;
    drawCalls=poolCalls=freeCalls=0;failAt=fail;
    int result=0;
    if(dx_open(hwnd)){
        if(rgb555 || !softScreen || switching || !tryRecover || (fail && fail<3))return -1;
        if(!lock_back() || !valid_back() || lock_back())return -2;
        if(lfb.ptr!=softScreen || lfb.pitch!=2*w || dx_clear() || dx_swap(0))return -3;
        if(fail==3){
            result=0x300; /* Closing while the software HUD is locked. */
        }else{
            if(!unlock_back() || unlock_back() || valid_back() || lfb.ptr || lfb.pitch)return -4;
            if(!dx_clear())return -5;
            if(dx_swap(fail==4) && dx_swap(fail==4)){
                if(tryRecover || dxFault)return -6;
                result=0x100;
            }else{
                if(!tryRecover || !dxFault || lock_back() || dx_swap(1))return -7;
                result=0x200;
            }
        }
        if(poolCalls!=1 || drawCalls!=1)return -8;
        dx_close();
    }
    if(drawCalls!=freeCalls || (fail==1 && poolCalls) || (fail==2 && !poolCalls))return -9;
    if(softScreen || dd || primary || back || exclusive || modeSet || lfb.ptr || lfb.pitch ||
       backLocked || switching || active || pending || dxFault)return -10;
    dx_close();
    return result+liveModes;
}
