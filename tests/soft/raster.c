/* Standalone PE32 harness, using the same DLL calling convention and
   slot/vertex values as the game. The Python test guards both ends. */
#include <stdint.h>
#include <stddef.h>
typedef unsigned int U;
typedef unsigned short Pixel;
typedef unsigned char Byte;
typedef struct {
    float x,y,z,r,g,b,ooz,a,oow,sow,tow,tw,s1,t1,w1;
} Vertex;
typedef struct {
    U id;
    const Byte *src;
    const U *pal;
    U sprite_id,changes,shape;
    int prev,next;
} Slot;
typedef struct {int size,count,head,tail,used;} Pool;
static Pool pools[5]={{8,10,0,0,0},{16,200,0,0,0},{32,150,0,0,0},
                      {64,188,0,0,0},{128,4,0,0,0}};
static Slot slots[552];
static unsigned short tileHint[1024];
static short texHeads[1024];
static int lastTexture,dxFault,hw,hh;
static U triangles,drops;
static Pixel *softScreen;
#include "../../src/ddraw/softdraw.inc"
#define EXPORT __declspec(dllexport)
EXPORT int init(Pixel *dest,int w,int h){
    softScreen=dest;hw=w;hh=h;
    return dx_draw_init() && dx_pools();
}
EXPORT int bind(int pool, Pixel *texture){
    Pool *p=pools+pool;
    dx_grow(p);
    dx_upload(p->tail,texture);
    dx_bind(p->tail);
    return p->size;
}
EXPORT unsigned draw(Vertex *v,int quad,unsigned cw){
    unsigned short mode=cw;
    __asm__ volatile("fldcw %0"::"m"(mode):"memory");
    dx_emit(v,quad);
    __asm__ volatile("fnstcw %0":"=m"(mode));
    return mode;
}
EXPORT int done(void){
    int success=dx_end()&&!drops&&triangles>0;
    dx_draw_free();
    return success && lastTexture==-1;
}
