/* Windows 95/98 x86 Glide and DirectX 6 renderers for the Oct 1997 Windows build.
   No CRT, no calls to Direct3D under the Windows loader lock. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define DIRECTDRAW_VERSION 0x0600
#define DIRECT3D_VERSION 0x0600
#include <windows.h>
#include <initguid.h>
#include <ddraw.h>
#include <d3d.h>
#include <stdint.h>
/* The compiler can lower structure initialisation to memset even in
   a freestanding build. Keep that operation local to this runtime. */
void * __cdecl memset(void *dst,int value,size_t count){
    void *p=dst;
    __asm__ volatile("rep stosb":"+D"(p),"+c"(count):"a"(value):"memory");
    return dst;
}
#define API __declspec(dllexport)
typedef unsigned int U;
typedef unsigned short Pixel;
typedef unsigned char Byte;
typedef struct {
    float x,y,z,r,g,b,ooz,a,oow;
    float sow,tow,tw, s1,t1,w1;
} Vertex;
typedef struct { int size; void *ptr; int pitch,mode,origin; } Lfb;
_Static_assert(sizeof(void*)==4 && sizeof(Vertex)==60,"requires Win32 vertex layout");
static uintptr_t base;
#define PTR(va) (base + ((va) - 0x400000u))
#define NUM(va) (*(int*)PTR(va))
#define GAME(va,type) ((type)PTR(va))
typedef void (__cdecl *VoidFn)(void);
typedef void (__cdecl *LayerFn)(int,int);
static HWND window;
static int active, drawing, pending, first, layer, failed;
static int width,height,bits,zoom,ox,oy,hw,hh,rr,gr,br,rp,gp,bp;
static U triangles,uploads,drops;
static IDirectDraw4 *dd;
static IDirectDrawSurface4 *back;
static Pixel *softScreen;
static IDirect3DDevice3 *dev;
static IDirect3DViewport3 *viewport;
static D3DDEVICEDESC caps3d;
static U liveModes;
static int tryRecover;
static int dxFault, rgb555, switching;
static void dx_fail(const char *where,HRESULT hr);
static Lfb lfb;

#include "settings.inc"
static void number(U n) {
    char v[12]; int i=11; v[i]=0;
    do {v[--i]=(char)('0'+n%10); n/=10;} while (n);
    logtxt(v+i);
}
static void logstats(void) {
    logtxt("Triangles ");number(triangles);
    logtxt("  texture uploads ");number(uploads);
    logtxt("  skipped draws ");number(drops); logtxt("\r\n");
}
/* Five independent LRU pools. Each backend owns its texture storage.
   Key includes palette, source, dimensions and the transparent-index flag. */
typedef struct {
    U id;
    const Byte *src;
    const U *pal;
    U sprite_id,changes;
    /* Win32 little-endian. All three inputs fit in a byte, the top
       byte stays zero. Compare the full shape with a single load. */
    union { U shape; struct { Byte w,h,cut,reserved; }; };
    int prev,next;
} Slot;
typedef struct {int size,count,head,tail,used;} Pool;
static Pool pools[5]={{8,10,0,0,0},{16,200,0,0,0},{32,150,0,0,0},
                      {64,188,0,0,0},{128,4,0,0,0}};
_Static_assert(sizeof(Slot)==32, "texture slot layout");
static Slot slots[552];
static unsigned short tileHint[1024],residentFrom[552];
static Pixel tex[128*128];
/* Index by the artwork address. The full key below is still authoritative.
   Bits 6..7 and 14..21 distinguish all 1024 tiles of one 256-wide atlas.
   Separate collision links leave the original per-size LRU order intact. */
static short texHeads[1024],texNext[552];
static int lastTexture;
#include "glide16.inc"
#include "draw3d.inc"
#define CPU_DRAW 1
#define GTA_SHARED 1
#define dx_draw_init sw_draw_init
#define dx_draw_free sw_draw_free
#define dx_end sw_end
#define dx_bind sw_bind
#define dx_emit sw_emit
#define dx_pools sw_pools
#include "softdraw.inc"
#undef dx_pools
#undef dx_emit
#undef dx_bind
#undef dx_end
#undef dx_draw_free
#undef dx_draw_init
static inline U tex_bucket(const Byte *src) {
    uintptr_t a=(uintptr_t)src;
    return (a^(a>>6)^(a>>12))&1023u;
}
static inline void use_texture(int i) {
    if(lastTexture!=i){
        if(videoDriver==VIDEO_GLIDE)glide_bind(i);
        else if(videoDriver==VIDEO_D3D)dx_bind(i);
        else sw_bind(i);
        lastTexture=i;
    }
}
static int pools_init(void){
    if(videoDriver==VIDEO_GLIDE)return glide_pools();
    return videoDriver==VIDEO_D3D?dx_pools():sw_pools();
}
static inline Pixel to565(U x) {
    if(bits==16 && rp==11 && gp==5 && bp==0) return (Pixel)x;
    U r=(((x>>rp)<<rr)&255),g=(((x>>gp)<<gr)&255),b=(((x>>bp)<<br)&255);
    return (Pixel)(((r&248)<<8)|((g&252)<<3)|(b>>3));
}
/* The backend consumes const vertices. Only position, depth and texture
   coordinates vary. Set the fixed RGBA channels once. */
#define FG {.r=128,.g=128,.b=128,.a=128}
static Vertex v[4]={FG,FG,FG,FG};
#undef FG
#include "motion.inc"
/* Convert only referenced palette entries, once per upload. Match the
   original software sampler's five-bit green expansion and its key.
   Unused edges and the transparent index both take the same key. */
static inline Pixel sw_colour(U *lut,const U *pal,U k){
    U t=lut[k];
    if(!t){
        U c=to565(pal[k*64]);
        t=lut[k]=0x10000u|(c&0xffdfu)|((c>>5)&32u);
    }
    return (Pixel)t;
}
static __attribute__((noinline)) void sw_upload_tex(const Slot *s,int n,const Byte *copy){
    int i=(int)(s-slots),w=s->w,h=s->h,pitch=copy?w:256;
    const Byte *src=copy?copy:s->src;
    const U *pal=s->pal;
    Pixel *dst=softTile[i];
    static U table[256];
    U *p=table,count=256;
    __asm__ volatile("rep stosl" : "+D"(p), "+c"(count) : "a"(0u) : "memory");
    if(s->cut)table[0]=0x10000u|SOFT_KEY;
    for(int y=0;y<h;y++,dst+=n){
        const Byte *row=src+y*pitch;
        int x=0;
        for(;x+3<w;x+=4){
            dst[x]=sw_colour(table,pal,row[x]);
            dst[x+1]=sw_colour(table,pal,row[x+1]);
            dst[x+2]=sw_colour(table,pal,row[x+2]);
            dst[x+3]=sw_colour(table,pal,row[x+3]);
        }
        for(;x<w;x++)dst[x]=sw_colour(table,pal,row[x]);
        for(;x<n;x++)dst[x]=SOFT_KEY;
    }
    if(h<n){
        U pairs=(U)(n-h)*n/2;
        __asm__ volatile("rep stosl" : "+D"(dst), "+c"(pairs) : "a"(SOFT_KEY*65537u) : "memory");
    }
    softMasked[i]=s->cut || w<n || h<n;
    lastTexture=-1;
    uploads++;
}
static inline U texel(const U *pal,U index,int cut) {
    U color=to565(pal[index*64]);
    return ((color>>1)&0x7fe0)|(color&31)|((index||!cut)?0x8000:0);
}
/* Full map tiles have no edge padding. Convert RGB565 to ARGB1555
   only for colours used by this tile. The lookup table is cleared
   between uploads so time-of-day and palette changes are respected. */
static inline Pixel tile_colour(U *lut,const U *pal,U index,int cut){
    U entry=lut[index];
    if(!entry){
        U colour=pal[index*64];
        entry=0x10000u|((colour>>1)&0x7fe0)|(colour&31)|((index||!cut)?0x8000:0);
        lut[index]=entry;
    }
    return (Pixel)entry;
}
static __attribute__((noinline)) void upload_tex(const Slot *s,int n,const Byte *copy){
    if(videoDriver==VIDEO_DD){sw_upload_tex(s,n,copy);return;}
    int w=s->w,h=s->h,pitch=copy?w:256;
    const Byte *src=copy?copy:s->src;
    /* Resolve each referenced palette entry at most once per large upload.
       An extra bit distinguishes a real transparent black from an empty
       entry. No palette reads beyond those of the original converter. */
    static U lut[256];
    if(w*h>=256){
        U *p=lut,count=256;
        __asm__ volatile("rep stosl" : "+D"(p), "+c"(count) : "a"(0u) : "memory");
    }
    if(w==64 && h==64 && bits==16 && rp==11 && gp==5 && bp==0){
        const U *pal=s->pal;
        int cut=s->cut;
        for(int y=0;y<64;y++){
            const Byte *in=src+y*pitch;
            Pixel *out=tex+y*64;
            for(int x=0;x<64;x+=4){
                out[x]  =tile_colour(lut,pal,in[x],cut);
                out[x+1]=tile_colour(lut,pal,in[x+1],cut);
                out[x+2]=tile_colour(lut,pal,in[x+2],cut);
                out[x+3]=tile_colour(lut,pal,in[x+3],cut);
            }
        }
    }else for(int y=0;y<h;y++){
        Pixel *row=tex+n*y;
        const Byte *in=src+pitch*y;
        if(w*h>=256){
            for(int x=0;x<w;x++){
                U index=in[x],entry=lut[index];
                if(!entry)lut[index]=entry=0x10000u|texel(s->pal,index,s->cut);
                row[x]=(Pixel)entry;
            }
        }else{
            for(int x=0;x<w;x++)row[x]=(Pixel)texel(s->pal,in[x],s->cut);
        }
        if(w<n){
            Pixel *out=row+w;
            U count=(U)(n-w);
            __asm__ volatile("rep stosw" : "+D"(out), "+c"(count) : "a"(0u) : "memory");
        }
    }
    if(h<n){
        Pixel *out=tex+h*n;
        U count=(U)(n-h)*n/2;
        __asm__ volatile("rep stosl" : "+D"(out), "+c"(count) : "a"(0u) : "memory");
    }
    lastTexture=-1;
    if(videoDriver==VIDEO_GLIDE)glide_upload((int)(s-slots),tex);
    else dx_upload((int)(s-slots),tex);
    uploads++;
}
static inline void touch_texture(Pool *pool,int i){
    Slot *s=slots+i;
    if(i!=pool->head){
        slots[s->prev].next=s->next;
        if(s->next>=0)slots[s->next].prev=s->prev;else pool->tail=s->prev;
        s->prev=-1; s->next=pool->head;
        slots[s->next].prev=i;pool->head=i;
    }
    boundSlot=i;
    use_texture(i);
}
static int bind_tex(const Byte *src,int w,int h,int cut,U sprite_id,U changes,
                    const U *pal,const Byte *copy) {
    if(!src||!pal||(U)w-1>=128u||(U)h-1>=128u) {++drops;return 0;}
    if(videoDriver==VIDEO_DD && !softStore && (dxFault || !soft_allocate())){++drops;return 0;}
    static const Byte sizeClass[16]={0,1,2,2,3,3,3,3,4,4,4,4,4,4,4,4};
    Pool *pool=&pools[sizeClass[((w>h?w:h)-1)>>3]];
    U shape=(U)w|((U)h<<8)|((U)cut<<16);
    short *bucket=&texHeads[tex_bucket(src)];
    int n=pool->size,i=*bucket;
    for(;i>=0;i=texNext[i]){
        Slot *s=slots+i;
        if(s->src==src && s->pal==pal && s->shape==shape &&
           s->sprite_id==sprite_id && s->changes==changes) break;
    }
    if(i<0){
        if(videoDriver==VIDEO_D3D)dx_grow(pool);
        i=pool->tail;
        Slot *s=slots+i;
        if(s->src){
            short *old=&texHeads[tex_bucket(s->src)];
            while(*old>=0 && *old!=i)old=&texNext[*old];
            if(*old<0){++drops;return 0;}
            *old=texNext[i];
        }
        texNext[i]=*bucket;
        *bucket=(short)i;
        s->src=src;s->pal=pal;s->shape=shape;
        s->sprite_id=sprite_id;s->changes=changes;
        /* During recording, 'used' is the command about to be stored.
           During replay it equals the entire list length, so subsequent
           replays must validate every reference to this overwritten slot. */
        residentFrom[i]=(unsigned short)used;
        upload_tex(s,n,copy);
    }
    touch_texture(pool,i);
    return n;
}
static int select_tex(const Byte *src,int w,int h,int cut,U sprite_id,U changes) {
    return bind_tex(src,w,h,cut,sprite_id,changes,(const U*)(uintptr_t)NUM(0x7829fc),NULL);
}
static int tile(int id,int flags) {
    mutableSource=0;
    uintptr_t atlas=(U)NUM(0x782a00);
    if(!atlas || (U)id>=1024){drops++;return 0;}
    /* Each tile has a recent slot, including animated map tiles. This
       is only a hint. A palette switch, sprite reuse or eviction can
       invalidate it, so validate the complete key before touching LRU. */
    const Byte *src=(const Byte*)(atlas+((id>>4)<<16)+((id&12)<<12)+((id&3)<<6));
    const U *pal=(const U*)(uintptr_t)NUM(0x7829fc);
    U cut=(flags&128)!=0;
    int i=tileHint[id];
    Slot *s=slots+i;
    if(s->src==src && s->pal==pal && s->shape==(0x4040u|(cut<<16)) &&
       !(s->sprite_id|s->changes)){
        touch_texture(pools+3,i);
        return 64;
    }
    int n=bind_tex(src,64,64,cut,0,0,pal,NULL);
    if(n)tileHint[id]=(unsigned short)boundSlot;
    return n;
}
static void putv(int i,int x,int y,float u,float t,float depth) {
    Vertex *a=v+i;
    a->x=(float)(x*zoom+ox);a->y=(float)(y*zoom+oy);
    a->oow=1.0f/depth;
    a->sow=u*a->oow;a->tow=t*a->oow;
    a->tw=a->oow;
}
#define GTA_D3D_WALLS 1
#include "walls.h"
static inline void emit(int quad){
    if(videoDriver==VIDEO_GLIDE)glide_emit(v,quad);
    else if(videoDriver==VIDEO_D3D)dx_emit(v,quad);
    else sw_emit(v,quad);
}
typedef struct { int a[8]; } Face;
typedef struct { int a[18]; } Slope;
typedef struct { int a[11]; } Sprite;
/* The original rasterizer reads indexed pixels directly. Its destination
   is our bounded software screen. Never pass it a driver pointer. */
static int nativeDraw;
static inline int native_palette(void){
    /* The Win32 loops put each texel index into the second address
       byte. The game puts the selected subpalette in the low byte. */
    U pal=(U)NUM(0x7829fc);
    return pal && !(pal&0xff00u);
}
static inline int native_map(const int *a){
    /* Rotated tiles may use the game's 384-entry transpose cache.
       Nonstandard inputs use our general texture path instead. */
    return nativeDraw && (U)a[1]<384u && native_palette();
}
static inline int native_sprite(const int *a){
    return nativeDraw && a[0] && (Byte)a[9] && (Byte)a[10] && native_palette();
}
typedef void (__cdecl *StockFace)(Face);
typedef void (__cdecl *StockSlope)(Slope);
typedef void (__cdecl *StockSprite)(Sprite);
/* Test the signed low words, exactly as wall() and corners() do.
   An endpoint inside [0,limit] immediately rules out this axis.
   Keep grazing faces and let the renderer clip anything ambiguous. */
enum { LEFT_EDGE=1,RIGHT_EDGE,TOP_EDGE,BOTTOM_EDGE };
static inline int beyond(const int *a,int n,int limit,int side) {
    int first=(short)a[0];
    if((U)first<=(U)limit)return 0;
    if(first<0){
        if((short)a[1]>=0 || (n>=3 && (short)a[2]>=0) || (n==4 && (short)a[3]>=0))return 0;
        return side;
    }
    if((short)a[1]<=limit || (n>=3 && (short)a[2]<=limit) || (n==4 && (short)a[3]<=limit))return 0;
    return side+1;
}
/* A position can be visible for part of a replay even if both ends
   lie outside. Only reject if the same separating edge holds throughout
   the linear interpolation. A missing previous position means no blend. */
static int still_outside(const Command *c,int side){
    if(!c->previous)return 1;
    const short *q=poses[history^1].pos[c->previous-1].xy;
    int vertical=side>=TOP_EDGE,limit=vertical?height:width;
    for(U i=0;i<c->vertices;i++){
        int k=q[2*i+vertical];
        if((side&1)?k>=0:k<=limit)return 0;
    }
    return 1;
}
/* Save even rejected geometry in the normal history slot. A building
   entering the next frame must find its actual previous corners. No
   extra array is needed. Replay ignores slots with zero vertices. */
static int record_map(const int *a,int quad,int side){
    if(full || used>=MAX_COMMANDS){
        if(!full){full=1;++overflows;}
        return !side;
    }
    Position *p=poses[history].pos+used;
    Command *c=commands+used;
    c->vertices=quad?4:3;
    if(kind==5){
        for(U i=0;i<c->vertices;i++){
            p->xy[2*i]=(short)a[i+2];p->xy[2*i+1]=(short)a[i+6];
        }
    }else{
        int vertical=(kind-1)&1;
        U flags=(U)a[0];
        U m=wall_mode(vertical,(flags>>14)&3,(flags>>21)&3);
        /* Use the same reversal as wall_fast. The pair on the shared
           axis changes order only on horizontal faces. */
        const int *nearPair=a+2+((m&4)>>1), *farPair=a+4-((m&4)>>1);
        short *r=p->xy+vertical;
        r[0]=(short)nearPair[0];r[2]=(short)nearPair[1];
        r[4]=(short)farPair[1];r[6]=(short)farPair[0];
        if(vertical){
            p->xy[0]=p->xy[6]=(short)a[6];p->xy[2]=p->xy[4]=(short)a[7];
        }else{
            p->xy[1]=p->xy[3]=(short)a[6+((m&4)>>2)];
            p->xy[5]=p->xy[7]=(short)a[7-((m&4)>>2)];
        }
    }
    match_position(c,p);
    if(side && still_outside(c,side)){
        c->vertices=0;
        ++used;
        return 0;
    }
    return 1;
}
static int recorded_tile(const int *a,int quad,int side){
    /* Invalid tile requests have no corresponding history entry. */
    if((U)a[1]>=1024 || !NUM(0x782a00) || !NUM(0x7829fc)){++drops;return 0;}
    if(!record_map(a,quad,side))return 0;
    if(tile(a[1],a[0]))return 1;
    /* A cache failure must not leave a linked history slot free. */
    if(!full)commands[used++].vertices=0;
    return 0;
}
static inline int select_map(const int *a,int quad,int side){
    if(recording && cullMap)return recorded_tile(a,quad,side);
    return !side && tile(a[1],a[0]);
}
/* The exports retain the game's by-value stack layout. Pass a pointer
   within the DLL so the compiler need not copy all eight arguments. */
static void draw_face(const int *a,int type){
    int vertical=(type-1)&1,top=type>2;
    wall(vertical,a,top?(layer+1)*64*65537:layer);
    if(recording)keep_command(1);
    emit(1);
}
/* Keep the axes constant in the small per-emitter edge tests. The
   original caller identifies the wall for position matching. */
#define MAP_SITE ((U)(uintptr_t)__builtin_return_address(0)-(U)base-5u)
static inline __attribute__((always_inline)) void face(const int *a,int vertical,int top,U site){
    if(!drawing)return;
    int side=0;
    if(cullMap){
        side=beyond(a+6,2,vertical?width:height,vertical?LEFT_EDGE:TOP_EDGE);
        if(!side)side=beyond(a+2,4,vertical?height:width,vertical?TOP_EDGE:LEFT_EDGE);
    }
    int type=1+vertical+2*top;
    if(recording){kind=type;mapSite=site;}
    if(select_map(a,1,side))draw_face(a,type);
}
API void FxH(Face f){
    if(native_map(f.a)){GAME(0x4a72f5,StockFace)(f);return;}
    face(f.a,0,0,MAP_SITE);}
API void FxV(Face f){
    if(native_map(f.a)){GAME(0x4a75f2,StockFace)(f);return;}
    face(f.a,1,0,MAP_SITE);}
API void FxTopH(Face f){
    if(native_map(f.a)){GAME(0x4a72f5,StockFace)(f);return;}
    face(f.a,0,1,MAP_SITE);}
API void FxTopV(Face f){
    if(native_map(f.a)){GAME(0x4a75f2,StockFace)(f);return;}
    face(f.a,1,1,MAP_SITE);}
/* Flat sprites and slopes always have W=1. The native gameplay modes
   already supply screen coordinates. Skip eight integer multiplies
   per quad and load the signed low words directly into the x87. */
static inline void flat_xy(Vertex *dst,const int *xy){
    dst->x=wall_coord(xy);dst->y=wall_coord(xy+4);
}
static inline void flat_uv(Vertex *dst,float u,float t){
    dst->oow=dst->tw=1.0f;dst->sow=u;dst->tow=t;
}
static void corners(const int *xy,float u,float t,float d,int quad){
    if(zoom==1 && !ox && !oy){
        flat_xy(v,xy);flat_xy(v+1,xy+1);flat_xy(v+2,xy+2);
        if(quad)flat_xy(v+3,xy+3);
    }else{
        for(int i=0;i<3+quad;i++){
            v[i].x=(short)xy[i]*zoom+ox;
            v[i].y=(short)xy[i+4]*zoom+oy;
        }
    }
    flat_uv(v,u-d,d);
    flat_uv(v+1,d,d);
    flat_uv(v+2,d,t-d);
    if(quad)flat_uv(v+3,u-d,t-d);
    if(recording)keep_command(quad);
    emit(quad);
}
API void FxSlope(Slope f){
    if(native_map(f.a)){GAME(0x4a79d0,StockSlope)(f);return;}

    if(!drawing)return;
    kind=5;mapSite=MAP_SITE;
    int quad=(short)f.a[13]>=0,side=0;
    if(cullMap){
        side=beyond(f.a+2,3+quad,width,LEFT_EDGE);
        if(!side)side=beyond(f.a+6,3+quad,height,TOP_EDGE);
    }
    if(select_map(f.a,quad,side))corners(f.a+2,255,255,0,quad);
}
static void sprite(const int *args,int alt){
    if(!drawing)return;
    int w=(Byte)args[9],h=(Byte)args[10];
    const Byte *src=(const Byte*)(uintptr_t)args[0];
    U sprite_id=0,changes=0;
    kind=6+alt;mutableSource=0;
    /* The ten mutable sprite buffers can acquire new vehicle damage etc.
       The source address alone does not identify their current contents. */
    for(int i=0;i<10;i++){
        const U *record=(const U*)PTR(0x679648+16*i);
        if(record[0]==(uintptr_t)src){mutableSource=1;sprite_id=record[1];changes=record[2];break;}
    }
    /* The pools are powers of two. Each scale is exact, including for
       the two halves of a wide sprite. Avoid x87 divisions per corner. */
    static const float scale[17]={
        [1]=255.0f/8,[2]=255.0f/16,[4]=255.0f/32,[8]=255.0f/64,[16]=255.0f/128
    };
    float inset=alt?0.0f:0.5f;
    if(w<=128){
        int n=select_tex(src,w,h,1,sprite_id,changes);
        if(n) corners(args+1,scale[n>>3]*w,scale[n>>3]*h,inset,1);
        return;
    }
    /* Five sprite definitions in each of the supplied styles exceed 128 pixels.
       Split at a common screen edge to keep the DOS-sized texture pools. */
    if(!src){drops++;return;}
    int left[8],right[8];
    for(int j=0;j<8;j+=4){
        int a=(short)args[1+j],b=(short)args[2+j],c=(short)args[3+j],d=(short)args[4+j];
        left[j]=right[j+1]=b+(a-b)*128/w;
        left[j+1]=b;left[j+2]=c;
        left[j+3]=right[j+2]=c+(d-c)*128/w;
        right[j]=a;right[j+3]=d;
    }
    int n=select_tex(src,128,h,1,sprite_id,changes);
    if(n)corners(left,255.0f,scale[n>>3]*h,inset,1);
    n=select_tex(src+128,w-128,h,1,sprite_id,changes);
    if(n)corners(right,scale[n>>3]*(w-128),scale[n>>3]*h,inset,1);
}
/* The same two native sprite emitters serve the world and HUD markers.
   Leave the LFB before even selecting a texture. A single marker may
   involve two uploads and four triangles. */
static int hudLocked;
static void lock_hud(void);
static void unlock_hud(void);
static inline void draw_sprite(const int *args,int alt){
    if(!hudLocked){sprite(args,alt);return;}
    unlock_hud();
    sprite(args,alt);
    lock_hud();
}
API void FxSprite(Sprite s){
    if(native_sprite(s.a)){GAME(0x4a7b3c,StockSprite)(s);return;}
    draw_sprite(s.a,0);}
API void FxSpriteAlt(Sprite s){
    if(native_sprite(s.a) && NUM(0x7829f8)){GAME(0x4a7c89,StockSprite)(s);return;}
    draw_sprite(s.a,1);}
API void FxLayer(int z,int slot){
    layer=z;GAME(0x42b630,LayerFn)(z,slot);
    if(recording){
        /* Layer 6 is produced by the unhooked prologue, immediately
           before layer 5. Save it before the next bank swap. */
        if(z==5)remember_grid(6,slot^1);
        remember_grid(z,slot);
    }
}

/* The menu and the replayable HUD can reuse one allocation. Original
   mode and multiplayer normally need no RAM screen during gameplay. */
enum { MAX_WIDTH=1024, MAX_HEIGHT=768 };
/* 32-bit conversion is retained for the 640x480 compatibility tests.
   All live surfaces use two bytes per pixel. */
/* Two rows at the maximum live resolution on either side of each
   surface. Check the active edge even for smaller modes. Padding is part
   of the allocation, never in adjacent GTA memory. */
enum { GUARD_WORDS=1024, SURFACE_WORDS=MAX_WIDTH*MAX_HEIGHT/2 };
static U *ui;
static U uiWords, guardFaults, guardFrames;
static int boundRows;
static void arm_edges(U *p,U n){
    for(int i=0;i<GUARD_WORDS;i++){
        p[i-GUARD_WORDS]=0xa65b39c7u;
        p[n+i]=0xc7395ba6u;
    }
}
static void check_edges(const volatile U *p,U n,U flag,const char *where){
    if(!n || (guardFaults&flag))return;
    for(int i=0;i<GUARD_WORDS;i++){
        int pre=p[i-GUARD_WORDS]!=0xa65b39c7u;
        if(pre || p[n+i]!=0xc7395ba6u){
            guardFaults|=flag;
            logtxt("GUARD FAIL: ");logtxt(where);
            logtxt(pre?" before start, dwords ":" after end, dwords ");
            number(pre?GUARD_WORDS-i:i+1);
            logtxt(" at ");number(width);logtxt("x");number(height);
            logtxt(" frame ");number(guardFrames);logtxt("\r\n");
            break;
        }
    }
}
static void check_surfaces(void){
    check_edges(ui,uiWords,1,"screen/HUD");
}
/* 42B7E0 builds seven centred rectangles in 5F07A0..5F08B7. The
   widest supplies the inclusive vertex limits to 42B630. Each bank
   has 65 x 65 vertices, so no rectangle may span over 64 tiles.
   Only an oversized draw changes these transient rendering records.
   Keep the world centre and original camera scale for every layer. */
enum { LAYERS=7, STRIDE=10, GRID_MAX=64 };
static int savedGrid[LAYERS*STRIDE];
static U gridClips;
static int guard_grid(void){
    int *p=(int*)PTR(0x5f07a0);
    int gx=p[68],gy=p[69];
    if(gx<=GRID_MAX && gy<=GRID_MAX)return 0;
    if(!gridClips++){
        logtxt("Grid clipped: ");number((U)gx);logtxt("x");number((U)gy);
        logtxt(" tiles at ");number(width);logtxt("x");number(height);logtxt("\r\n");
    }
    for(int i=0;i<LAYERS*STRIDE;i++)savedGrid[i]=p[i];
    int mx=(gx>GRID_MAX?GRID_MAX:gx)/2, my=(gy>GRID_MAX?GRID_MAX:gy)/2;
    for(int i=0;i<LAYERS;i++,p+=STRIDE){
        int x=p[8],y=p[9];
        if(x>GRID_MAX)x=GRID_MAX;
        if(y>GRID_MAX)y=GRID_MAX;
        p[6]+=(p[8]-x)/2;
        p[7]+=(p[9]-y)/2;
        p[8]=x;p[9]=y;
        p[0]=my-y/2;p[1]=my;
        p[2]=mx-x/2;p[3]=mx;
        p[4]=my*2-1;p[5]=mx*2-1;
    }
    return 1;
}
static void restore_grid(void){
    int *p=(int*)PTR(0x5f07a0);
    for(int i=0;i<LAYERS*STRIDE;i++)p[i]=savedGrid[i];
}
static void report_edges(void){
    check_surfaces();
    logtxt("RAM surface guards: ");logtxt(guardFaults?"FAIL":"OK");
    logtxt("  gameplay frames ");number(guardFrames);
    logtxt("  grid clips ");number(gridClips);logtxt("\r\n");
}
static uintptr_t oldrows[MAX_HEIGHT];
static int oldbyte,oldpixel,savedScreen[3];
static unsigned short leftEdge[MAX_HEIGHT],rightEdge[MAX_HEIGHT];
static int spansValid;
#include "hud.inc"
/* Compiled for i486 or later. Clear only the ordinary RAM backing
   store, with no reads from the board and no MMX requirement. */
static inline void empty_ui(U *dst,U count) {
    __asm__ volatile("rep stosl" : "+D"(dst), "+c"(count)
                     : "a"(0xfafafafau) : "memory");
}
static void bind_ui(void) {
    int bytes=bits==32?4:2;
    int row=width*bytes;
    U words=(U)(row*height)/4u;
    uintptr_t *rows=(uintptr_t*)PTR(0x5f3ac8);
    oldbyte=NUM(0x5f3ab4);oldpixel=NUM(0x5f3abc);
    savedScreen[0]=NUM(0x57fae4);savedScreen[1]=NUM(0x4bfa98);savedScreen[2]=NUM(0x737034);
    NUM(0x5f3ab4)=row;NUM(0x5f3abc)=width;
    NUM(0x57fae4)=NUM(0x4bfa98)=NUM(0x737034)=(int)(uintptr_t)ui;
    if(!spansValid)empty_ui(ui,words);
    for(int i=0;i<height;i++){
        oldrows[i]=rows[i];rows[i]=(uintptr_t)ui+row*i;
        if(spansValid && rightEdge[i]>leftEdge[i])
            empty_ui((U*)rows[i]+leftEdge[i]/2,(rightEdge[i]-leftEdge[i])/2);
    }
    spansValid=0;
}
static void restore_ui(void) {
    uintptr_t *rows=(uintptr_t*)PTR(0x5f3ac8);
    uintptr_t expect=(uintptr_t)ui;
    for(int i=0;i<height;i++){
        if(rows[i]!=expect && !(guardFaults&4u)){
            guardFaults|=4u;
            logtxt("GUARD FAIL: HUD row pointer ");number((U)i);logtxt("\r\n");
        }
        rows[i]=oldrows[i];
        expect+=width*(bits==32?4:2);
    }
    NUM(0x5f3ab4)=oldbyte;NUM(0x5f3abc)=oldpixel;
    NUM(0x57fae4)=savedScreen[0];NUM(0x4bfa98)=savedScreen[1];NUM(0x737034)=savedScreen[2];
}
#include "devices.inc"
static int composite(int reuse) {
    int sparse=!reuse && changed_rows();
    if(!lock_back())return 0;
    int ok=valid_back();
    if(ok && !rgb555 && bits==16 && rp==11 && gp==5 && bp==0 && zoom==1 && !ox && !oy &&
       !(width&15) && !(((uintptr_t)lfb.ptr|lfb.pitch)&3) && (!reuse || spansValid)){
        composite565(reuse,sparse);
    } else if(ok){
        U mark=bits==32?0xfafafafa:0xfafa;
        for(int y=0;y<height;y++){
            volatile Pixel *row=(volatile Pixel*)((Byte*)lfb.ptr+lfb.pitch*(oy+y*zoom))+ox;
            int x=reuse?leftEdge[y]:0, end=reuse?rightEdge[y]:width;
            int lo=width,hi=0;
            for(;x<end;x++){
                int i=y*width+x;
                U raw=bits==32?ui[i]:((Pixel*)ui)[i];
                if(raw==mark)continue;
                if(!reuse && timed){if(x<lo)lo=x;hi=x+1;}
                Pixel c=to565(raw);
                if(rgb555)c=to555(c);
                if(zoom==1)row[x]=c;
                else {
                    int j=2*x;
                    row[j]=row[j+1]=c;
                    row[j+lfb.pitch/2]=row[j+lfb.pitch/2+1]=c;
                }
            }
            if(!reuse && timed){leftEdge[y]=(unsigned short)lo;rightEdge[y]=(unsigned short)hi;}
        }
    }
    return unlock_back() && ok;
}
static void close_display(void) {
    if(active || dd){
        if(videoDriver==VIDEO_GLIDE)glide_close();
        else if(videoDriver==VIDEO_D3D)dx_close();
        else sw_close();
        logtxt("Display closed. ");logstats();
    }
}
static void shut(void){close_display();}
static int start(void) {
    width=NUM(0x5f5560);height=NUM(0x5f5564);bits=NUM(0x5f5558);
    logtxt("Display ");number(width);logtxt(" x ");number(height);logtxt(" x ");number(bits);logtxt("\r\n");
    if(width<1||height<1||width>MAX_WIDTH||height>MAX_HEIGHT||(width&1)||
       (bits==32 && width*height>MAX_WIDTH*MAX_HEIGHT/2)||
       (bits!=15&&bits!=16&&bits!=32)){
        logtxt("Invalid screen format.\r\n");return 0;
    }
    rr=NUM(0x57fd60)&7; gr=NUM(0x57fd28)&7; br=NUM(0x57ff68)&7;
    rp=NUM(0x57fb10)&31;gp=NUM(0x57ff70)&31;bp=NUM(0x57fd24)&31;
    if(width==512 && height==384){hw=512;hh=384;}
    else if(width<=640 && height<=480){hw=640;hh=480;}
    else if(width<=800 && height<=600){hw=800;hh=600;}
    else {hw=1024;hh=768;}
    zoom=(width*2<=hw && height*2<=hh)?2:1;
    ox=(hw-width*zoom)/2;oy=(hh-height*zoom)/2;
    HWND hwnd=window?window:GetActiveWindow();
    if(videoDriver==VIDEO_GLIDE){
        if(!glide_open(hwnd))return 0;
    }else{
        if(!load_dx())return 0;
        if(!(videoDriver==VIDEO_D3D?dx_open(hwnd):sw_open(hwnd)))return 0;
    }
    active=first=1;pending=0;triangles=uploads=drops=0;
    logtxt("Renderer ready: ");logtxt(video_name(videoDriver));logtxt("\r\n");
    return 1;
}
static void music_pump(void);
static void music_stop(void);
#include "display.inc"
#include "dialogs.inc"
#include <mmsystem.h>
#include "wav.inc"
#include "music.inc"
#include "music_menu.inc"
/* The game checks this same "leave level" operation at the end of each
   iteration. It unwinds audio, input and level state through normal code. */
static void stop_level(const char *reason) {
    if(window)FxFatal(reason);
    shut();
    logtxt(reason);logtxt("\r\n");
    failed=1;
    GAME(0x42eb60,VoidFn)();
    MessageBoxA(NULL,reason,"Grand Theft Auto",MB_OK|MB_ICONERROR|MB_SETFOREGROUND);
}
#include "present.inc"
#include "fps.inc"
#include "direct.inc"
API void FxDraw(void){
    setup();pump();
    if(failed){GAME(0x42eb60,VoidFn)();return;}
    if(suspended){
        /* Multiplayer keeps ticking and collecting inputs. Preserve
           the native frame-skip countdown without any rendering. */
        if(NUM(0x5f3a8c)==1){
            int n=NUM(0x5f3a94);
            NUM(0x5f3a94)=n?n-1:4;
        }
        return;
    }
    if(!active && !start()){
        stop_level("Could not start the selected video driver.");
        return;
    }
    int m=NUM(0x5f3a8c);
    if(m!=0 && (m!=1||NUM(0x5f3a94)!=0)){
        reset_motion();
        /* Match the Windows slow-frame counter without presenting a software frame. */
        if(m==1) --NUM(0x5f3a94);
        return;
    }
    int direct=use_direct_hud();
    if(!direct && !prepare_ui()){
        /* F8 can request interpolation without going through FxMode.
           If there is no room, retain the current display and resume
           Original timing. Keep the user's saved preference intact. */
        if(!in_game || !directHUD || !rateMode){
            stop_level("Not enough memory for the HUD.");return;
        }
        report_motion();reset_motion();rateMode=0;
        logtxt("Not enough RAM for HUD replay. Using Original.\r\n");
        direct=use_direct_hud();
        if(!direct){stop_level("Not enough memory for the HUD.");return;}
    }
    if(direct && ui){check_surfaces();release_ui();}
    if(direct!=lastDirect){
        if(direct && softStore)sw_pools();
        logtxt(direct?"HUD: direct.\r\n":"HUD: buffered.\r\n");
        lastDirect=direct;
    }
    begin_motion();
    if(!direct)bind_ui();
    lastTexture=-1;
    if(!video_clear()){if(ui)restore_ui();reset_motion();return;}
    int clipped=guard_grid();
    cullMap=in_game && zoom==1 && !ox && !oy && width==hw && height==hh;
    layer=0;drawing=1;
    if(videoDriver==VIDEO_DD && direct && !recording && softScreen && NUM(0x782a00) && !(NUM(0x782a00)&65535)){
        /* The game supplied all projection and lighting inputs. Reuse
           its own fixed-point loops when no history needs recording. */
        lock_hud();
        if(hudLocked){
            nativeDraw=1;
            if(first)logtxt("Original Windows software rasteriser.\r\n");
        }
        GAME(0x42efe0,VoidFn)();
        nativeDraw=0;
    }else
    if(direct)draw_direct(m);
    else GAME(0x42efe0,VoidFn)();
    drawing=0;
    if(*(const Byte*)PTR(0x6783fc) && !NUM(0x655074) && NUM(0x5f3a90)==1)
        draw_fps();
    else fpsLive=0;
    if(hudLocked)unlock_hud();
    if(recording){sceneReady=!full;recording=0;}
    if(clipped)restore_grid();
    if(ui)restore_ui();
    ++guardFrames;
    if(ui)check_surfaces();
    if(dxFault){pending=0;return;}
    if(ui && !composite(0)){
        if(dxFault){pending=0;return;}
        stop_level("Display back-buffer access failed. For diagnostics set LogFile=1 under [General] in the game INI.");
        return;
    }
    if(first){logtxt("First frame. ");logstats();}
    pending=1;
}
static void flip(void){
    if(active && pending){
        pending=0;
        if(!video_swap(vsync_enabled()))return;
        ++renderFrames;
        if(first){logtxt("First swap returned.\r\n");first=0;save_selection();}
    }
}
API void FxPresent(void) {
    setup();pump();
    if (active && pending && timed && can_smooth()) {
        motion_present();
        if(first && timed && !dxFault){logtxt("First swap returned.\r\n");first=0;save_selection();}
    } else flip();
}
API void FxFinish(void) {
    setup();flip();failed=0;
    report_motion();reset_motion();
    if(window){logtxt("Level end. ");logstats();report_edges();}
    else {release_ui();shut();close_log();}
}
