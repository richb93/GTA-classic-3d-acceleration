/* Windows Glide 2. Probe and display ownership are independent. A failed
   probe must leave no DLL reference, bound entry or live hardware state. */
_Static_assert(sizeof(Lfb)==20 && sizeof(Vertex)==60,"Win32 Glide 2 layout");
typedef struct {
#define X(ret,name,n,args) ret (WINAPI *name) args;
#include "glide.inc"
#undef X
} GlideIAT;
_Static_assert(sizeof(GlideIAT)==96,"unexpected Glide import layout");
static GlideIAT gl;
static HMODULE glideLibrary;
static int glideInitialized,glideOpened,glideLocked;
static U glideConfig[1024];

/* A write-only upper-left origin, 16-bit back-buffer lock. Verify address,
   stride, mode and orientation before publishing any pointers to the game. */
static int glide_lock(void){
    if(!glideOpened || glideLocked)return 0;
    lfb.size=sizeof(lfb);lfb.ptr=NULL;lfb.pitch=lfb.mode=lfb.origin=0;
    if(!gl.grLfbLock(1,1,0,0,0,&lfb)){lfb.ptr=NULL;lfb.pitch=0;return 0;}
    glideLocked=1;
    return 1;
}
static int glide_valid(void){
    uintptr_t p=(uintptr_t)lfb.ptr;
    int step=lfb.pitch;
    return glideLocked && p && step>=hw*2 && step<=32768 && !((p|step)&1) &&
           p<=UINTPTR_MAX-(U)(step*hh-1) && !lfb.mode && !lfb.origin;
}
static int glide_unlock(void){
    if(!glideLocked)return 0;
    glideLocked=0;lfb.ptr=NULL;lfb.pitch=0;
    return gl.grLfbUnlock(1,1);
}
static void glide_close(void){
    int previous=switching;
    switching=1;
    if(glideLocked)glide_unlock();
    if(glideOpened){
        glideOpened=active=pending=0;
        gl.grSstWinClose();
    }
    if(glideInitialized){
        glideInitialized=0;
        gl.grGlideShutdown();
    }
    if(glideLibrary){
        HMODULE dll=glideLibrary;
        glideLibrary=NULL;
        memset(&gl,0,sizeof(gl));
        FreeLibrary(dll);
    }
    switching=previous;
}
/* Both callers close on failure. Do not initialise Glide until every
   required export, including the utility drawing functions, is bound. */
static int glide_query(void){
    glideLibrary=LoadLibraryA("GLIDE2X.DLL");
    if(!glideLibrary){logtxt("Cannot load GLIDE2X.DLL.\r\n");return 0;}
#define X(ret,name,size,args) do { \
        gl.name=(__typeof__(gl.name))(uintptr_t)GetProcAddress(glideLibrary,"_" #name "@" #size); \
        if(!gl.name){ \
            logtxt("GLIDE2X.DLL is missing _" #name "@" #size ".\r\n"); \
            return 0; \
        } \
    }while(0);
#include "glide.inc"
#undef X
    gl.grGlideInit();glideInitialized=1;
    memset(glideConfig,0,sizeof(glideConfig));
    if(!gl.grSstQueryHardware(glideConfig) || (int)glideConfig[0]<=0){
        logtxt("No 3dfx board reported by GLIDE2X.DLL.\r\n");
        return 0;
    }
    return 1;
}
static int glide_probe(void){
    if(glideOpened)return 1;
    if(glideLibrary)return 0;
    int previous=switching;
    switching=1;
    int ok=glide_query();
    glide_close();
    switching=previous;
    return ok;
}
/* Keep the old F11 memory and controller checks. H3 drivers can report
   a first-generation type and 2 MiB, with the 0x1000 revision flag.
   Only the framebuffer counts toward the two 16-bit colour pages. */
static U glide_modes(void){
    U type=glideConfig[1],fb=glideConfig[2],rev=glideConfig[3];
    int voodoo=(type==0 || type==3 || type==4);
    int integrated=voodoo && (type==4 || (rev&0x1000u));
    int sli=voodoo && glideConfig[5]==1;
    int firstGen=type==0 && rev<0x100 && glideConfig[4]==1 && fb<=4;
    logtxt("Glide board 0: type ");number(type);
    logtxt("  reported FB MB ");number(fb);logtxt("  revision ");number(rev);
    if(sli)logtxt("  SLI");
    logtxt("\r\n");
    if(voodoo && fb && !integrated && !sli){
        if(fb<2)return 3;
        if(fb<3 || firstGen)return 7;
    }
    return 15;
}
static int glide_pools(void){
    if(!glideOpened)return 0;
    int total=0;
    lastTexture=-1;
    for(int j=0;j<1024;j++){texHeads[j]=-1;tileHint[j]=0;}
    gl.guTexMemReset();
    U avail=gl.guTexMemQueryAvail(0);
    logtxt("Free TMU0 bytes ");number(avail);logtxt("\r\n");
    for(int p=0;p<5;p++){
        Pool *b=&pools[p];int side=b->size;
        b->head=b->tail=-1;b->used=0;
        for(int j=0;j<b->count;j++){
            if((U)total>=sizeof(slots)/sizeof(slots[0]))return 0;
            U id=gl.guTexAllocateMemory(0,3,side,side,11,0,5-p,5-p,3,0,0,1,1,0.0f,0);
            if(id==0xffffffffu)break;
            Slot *s=&slots[total];
            s->id=id;s->src=NULL;s->prev=b->tail;s->next=-1;
            if(b->tail>=0)slots[b->tail].next=total;else b->head=total;
            b->tail=total++;b->used++;
        }
        if(!b->used){logtxt("Texture pool unavailable at side ");number(side);logtxt("\r\n");return 0;}
    }
    logtxt("Texture slots ");number(total);logtxt("\r\n");
    return 1;
}
static int glide_open(HWND hwnd){
    if(glideLibrary)return 0;
    int res;
    if(hw==512 && hh==384)res=3;
    else if(hw==640 && hh==480)res=7;
    else if(hw==800 && hh==600)res=8;
    else if(hw==1024 && hh==768)res=12;
    else return 0;
    int previous=switching;
    switching=1;
    if(!glide_query())goto failed;
    gl.grSstSelect(0);
    if(!gl.grSstWinOpen(hwnd,res,0,0,0,2,0)){
        logtxt("grSstWinOpen failed.\r\n");goto failed;
    }
    glideOpened=1;
    gl.guColorCombineFunction(2);gl.grAlphaCombine(3,8,1,1,0);
    gl.grAlphaTestReferenceValue(128);gl.grAlphaTestFunction(4);
    gl.grTexMipMapMode(0,0,0);gl.grTexCombineFunction(0,1);
    gl.guColorCombineFunction(4);gl.grTexFilterMode(0,1,1);
    if(!glide_pools())goto failed;
    gl.grSstOrigin(0);
    if(!liveModes)liveModes=glide_modes();
    rgb555=0;dxFault=0;
    switching=previous;
    logtxt("Glide ready.\r\n");
    return 1;
failed:
    glide_close();
    switching=previous;
    return 0;
}
static inline void glide_bind(int i){gl.guTexSource(slots[i].id);}
static inline void glide_upload(int i,const Pixel *src){
    gl.guTexDownloadMipMap(slots[i].id,src,NULL);
}
static inline void glide_emit(const Vertex *v,int quad){
    gl.guDrawTriangleWithClip(v,v+1,v+2);++triangles;
    if(quad){gl.guDrawTriangleWithClip(v+2,v+3,v);++triangles;}
}
static int glide_clear(void){
    if(!glideOpened || glideLocked)return 0;
    gl.grBufferClear(0,0,0);
    return 1;
}
static int glide_swap(int sync){
    if(!glideOpened || glideLocked)return 0;
    gl.grBufferSwap(sync);
    return 1;
}
