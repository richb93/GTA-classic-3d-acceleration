/* Software textured primitives for the packed RGB565 DirectDraw page.
   The game has already sorted these faces. Write them immediately, in
   order, with no depth buffer and no pointers into driver memory. */
enum { SOFT_SHIFT=18, SOFT_ONE=1<<SOFT_SHIFT, SOFT_KEY=32 };
typedef struct {
    const Pixel *data;
    U n,maskX,maskY,cut;
    double scale;
} SoftSampler;
static SoftSampler softTex;
/* The native game reads indexed artwork directly. Allocate converted
   texels on the first non-native primitive, never for the menus. */
#ifdef CPU_DRAW
static Pixel *softStore;
#else
static Pixel softStore[1024*1024/sizeof(Pixel)];
#endif
static U softBytes=1024*1024;
static Pixel *softTile[sizeof(slots)/sizeof(slots[0])];
static Byte softMasked[sizeof(slots)/sizeof(slots[0])];
static int dx_draw_init(void){return softScreen!=NULL;}
static int dx_end(void){return !dxFault;}
static void dx_draw_free(void){
    lastTexture=-1;
    softTex.data=NULL;
#ifdef CPU_DRAW
    if(softStore)VirtualFree(softStore,0,MEM_RELEASE);
    softStore=NULL;
#endif
}
static int soft_layout(void){
    int limit[5]={8,62,32,108,2};
    if(softBytes==512*1024)limit[3]=44;
    for(int i=0;i<1024;i++){texHeads[i]=-1;tileHint[i]=0;}
    U start=0,idx=0;
    for(int j=0;j<5;j++){
        Pool *p=pools+j;
        U area=(U)p->size*p->size;
        p->head=idx;p->used=limit[j];
        for(int k=0;k<limit[j];k++,idx++){
            if(idx>=sizeof(slots)/sizeof(slots[0]) ||
               start+area>softBytes/sizeof(Pixel))return 0;
            Slot *s=slots+idx;
            s->src=NULL;s->id=p->size;
            s->prev=k?(int)idx-1:-1;
            s->next=(int)idx+1;
            softTile[idx]=softStore+start;
            start+=area;
        }
        p->tail=idx-1;slots[p->tail].next=-1;
    }
    return 1;
}
static int dx_pools(void){
    dx_draw_free();
#ifdef CPU_DRAW
    /* Clear even the hint for tile zero. A prior slot must never be
       reused after its texels were released on a mode change. */
    slots[0].src=NULL;
    for(int i=0;i<1024;i++){texHeads[i]=-1;tileHint[i]=0;}
    return 1;
#else
    return soft_layout();
#endif
}
#ifdef CPU_DRAW
static int soft_allocate(void){
    for(softBytes=1024*1024;softBytes>=512*1024;softBytes/=2){
        softStore=VirtualAlloc(NULL,softBytes,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
        if(softStore){
            logtxt(softBytes==1024*1024?"Software texture cache: 108 tiles.\r\n":
                                        "Software texture cache: 44 tiles.\r\n");
            return soft_layout();
        }
    }
    dx_fail("software textures",DDERR_OUTOFMEMORY);
    return 0;
}
#endif
#ifndef GTA_SHARED
static inline void dx_grow(Pool *p){(void)p;}
#endif
#ifndef CPU_DRAW
/* The independent raster probe supplies ARGB1555 test images. */
static void dx_upload(int i,const Pixel *src){
    /* Expand green to six bits by repeating its high bit. This makes
       0x0020 impossible for an opaque texel, including opaque black.
       Detect fully solid textures once, outside the hot pixel loops. */
    U n=slots[i].id,solid=0x8000;
    Pixel *dst=softTile[i];
    for(U k=0;k<n*n;k++){
        U c=src[k];solid&=c;
        dst[k]=(c&0x8000)?(Pixel)(((c&0x7fe0)<<1)|((c>>4)&32)|(c&31)):SOFT_KEY;
    }
    softMasked[i]=!solid;
}
#endif
static void dx_bind(int i){
    U n=slots[i].id;
    softTex.data=softTile[i];softTex.n=n;
    softTex.maskX=(n-1)<<SOFT_SHIFT;
    softTex.maskY=softTex.maskX*n;
    softTex.cut=softMasked[i];softTex.scale=n*(SOFT_ONE/256);
}

/* During one primitive the x87 rounds towards +infinity. This provides
   a single-instruction ceil on i486/Pentium. Restore the game's exact
   control word before leaving. Use extended precision for edge setup. */
static inline int soft_ceil(double x){
    int result;
    __asm__ volatile("fistpl %0":"=m"(result):"t"(x):"st");
    return result;
}
static inline U soft_fixed(double x){return (U)soft_ceil(x-0.5);}
static inline int soft_first(double x,int bound){
    /* Cover centres i+1/2, including top and left edges, excluding
       bottom and right. Absorb roundoff on exact half-pixel edges. */
    int i=soft_ceil(x-0.50000001);
    return i<0?0:i>bound?bound:i;
}
/* Unsigned 14.18 accumulators wrap naturally, also for mirrored negative
   coordinates. Pre-shift T by log2(side) to form the row offset. */
static inline void soft_span(int pos,int stride,int count,U s,U t,U ds,U dt){
    const Pixel *texels=softTex.data;
    U mx=softTex.maskX,my=softTex.maskY;
    t*=softTex.n;dt*=softTex.n;
    if(softTex.n==64 && ds==0 && stride!=1){
        const Pixel *col=texels+((s&mx)>>SOFT_SHIFT);
        t<<=2;dt<<=2;
        if(softTex.cut){
            for(int k=0;k<count;k++,pos+=stride,t+=dt){
                Pixel c=col[(t>>26)<<6];
                if(c!=SOFT_KEY)softScreen[pos]=c;
            }
        }else{
            for(int k=0;k<count;k++,pos+=stride,t+=dt)
                softScreen[pos]=col[(t>>26)<<6];
        }
    }else if(!dt && stride==1){
        const Pixel *row=texels+((t&my)>>SOFT_SHIFT);
        Pixel *dst=softScreen+pos;
        if(softTex.cut){
            for(int k=0;k<count;k++,s+=ds){
                Pixel c=row[(s&mx)>>SOFT_SHIFT];
                if(c!=SOFT_KEY)dst[k]=c;
            }
        }else if(softTex.n==64){
            s<<=8;ds<<=8;
            if(count>=4){
                Pixel *end=dst+(count&~3);
                __asm__ volatile(
                    "1:\n\t"
                    ".set jh,0\n\t"
                    ".rept 2\n\t"
                    "movl %0,%%eax\n\t"
                    "addl %2,%0\n\t"
                    "shrl $26,%%eax\n\t"
                    "movl %0,%%edx\n\t"
                    "movzwl (%3,%%eax,2),%%eax\n\t"
                    "shrl $26,%%edx\n\t"
                    "addl %2,%0\n\t"
                    "movzwl (%3,%%edx,2),%%edx\n\t"
                    "movw %%ax,jh(%1)\n\t"
                    "movw %%dx,2+jh(%1)\n\t"
                    ".set jh,jh+4\n\t"
                    ".endr\n\t"
                    "addl $8,%1\n\t"
                    "cmpl %4,%1\n\t"
                    "jne 1b"
                    :"+&r"(s),"+&r"(dst):"rm"(ds),"r"(row),"rm"(end)
                    :"eax","edx","cc","memory");
            }
            for(int k=0;k<(count&3);k++,s+=ds)dst[k]=row[s>>26];
        }else{
            for(int k=0;k<count;k++,s+=ds)dst[k]=row[(s&mx)>>SOFT_SHIFT];
        }
    }else if(stride==1 && softTex.cut){
        Pixel *dst=softScreen+pos;
        for(int k=0;k<count;k++,s+=ds,t+=dt){
            Pixel c=texels[((s&mx)|(t&my))>>SOFT_SHIFT];
            if(c!=SOFT_KEY)dst[k]=c;
        }
    }else if(softTex.cut){
        for(int k=0;k<count;k++,pos+=stride,s+=ds,t+=dt){
            Pixel c=texels[((s&mx)|(t&my))>>SOFT_SHIFT];
            if(c!=SOFT_KEY)softScreen[pos]=c;
        }
    }else{
        for(int k=0;k<count;k++,pos+=stride,s+=ds,t+=dt)
            softScreen[pos]=texels[((s&mx)|(t&my))>>SOFT_SHIFT];
    }
}

/* In an axis-aligned face the column offsets repeat for every row.
   Resolve mirror, wrapping, scale and 90-degree turns outside the rows.
   The longest supported scan line is 1024 pixels. */
static U softColumn[1024];
static void soft_rows(int x,int y,int w,int h,U s,U t,U ds,U dt,int rotated){
    U n=softTex.n,mask=softTex.maskX,step=rotated?n:1,rowStep=rotated?1:n;
    int offset=y*hw+x;
    const Pixel *src=softTex.data;
    int solid=!softTex.cut;
    /* For a monotone sequence, every integer step lies in a pair of
       consecutive values. If the average is exactly 1, all are 1.
       Limit the step and extent before testing the unwrapped endpoints. */
    U first=(s&mask)>>SOFT_SHIFT;
    if(solid && !rotated && ds<2*SOFT_ONE && first+w<=n &&
       ((s&(mask|(SOFT_ONE-1)))+(w-1)*ds)>>SOFT_SHIFT==first+w-1){
        src+=first;
        for(int j=0;j<h;j++,t+=dt){
            const Pixel *p=src+(((t&mask)>>SOFT_SHIFT)*n);
            Pixel *q=softScreen+offset;
            U words=(U)w/2;
            __asm__ volatile("rep movsl":"+S"(p),"+D"(q),"+c"(words)::"memory");
            if(w&1)*q=*p;
            offset+=hw;
        }
        return;
    }
    for(int i=0;i<w;i++,s+=ds)softColumn[i]=((s&mask)>>SOFT_SHIFT)*step;
    for(int j=0;j<h;j++,t+=dt){
        const Pixel *p=src+(((t&mask)>>SOFT_SHIFT)*rowStep);
        Pixel *out=softScreen+offset;
        int i=0;
        if(solid){
            int cnt=w&~7;
            if(cnt){
                /* Read two independent columns before dereferencing either.
                   This spaces the load and its address dependency on a P5.
                   Word stores support odd X without misaligned dword writes. */
                int left=-cnt;
                __asm__ volatile(
                    "1:\n\t"
                    ".set j0,0\n\t"
                    ".rept 4\n\t"
                    "movl j0*4(%1,%0,4),%%eax\n\t"
                    "movl 4+j0*4(%1,%0,4),%%edx\n\t"
                    "movzwl (%2,%%eax,2),%%eax\n\t"
                    "movzwl (%2,%%edx,2),%%edx\n\t"
                    "movw %%ax,j0*2(%3,%0,2)\n\t"
                    "movw %%dx,2+j0*2(%3,%0,2)\n\t"
                    ".set j0,j0+2\n\t"
                    ".endr\n\t"
                    "addl $8,%0\n\t"
                    "jnz 1b"
                    :"+&r"(left):"r"(softColumn+cnt),"r"(p),"r"(out+cnt)
                    :"eax","edx","cc","memory");
            }
            for(i=cnt;i<w;++i)out[i]=p[softColumn[i]];
        }else{
            for(;i+3<w;i+=4){
                Pixel a=p[softColumn[i]],b=p[softColumn[i+1]];
                Pixel c=p[softColumn[i+2]],d=p[softColumn[i+3]];
                if(a!=SOFT_KEY)out[i]=a;
                if(b!=SOFT_KEY)out[i+1]=b;
                if(c!=SOFT_KEY)out[i+2]=c;
                if(d!=SOFT_KEY)out[i+3]=d;
            }
            for(;i<w;++i){
                Pixel value=p[softColumn[i]];
                if(value!=SOFT_KEY)out[i]=value;
            }
        }
        offset+=hw;
    }
}
static int soft_rectangle(const Vertex *v){
    const Vertex *a=v,*b=v+1,*c=v+2,*d=v+3;
    if(a->y!=b->y){b=v+3;d=v+1;}
    if(a->x!=d->x || b->x!=c->x || a->y!=b->y || d->y!=c->y ||
       a->tw!=b->tw || a->tw!=c->tw || a->tw!=d->tw)return 0;
    int rotated=a->sow!=d->sow || b->sow!=c->sow || a->tow!=b->tow || d->tow!=c->tow;
    if(rotated && (a->tow!=d->tow || b->tow!=c->tow ||
                   a->sow!=b->sow || d->sow!=c->sow))return 0;
    int x0=soft_first(a->x,hw),x1=soft_first(c->x,hw);
    int y0=soft_first(a->y,hh),y1=soft_first(c->y,hh);
    if(x0==x1 || y0==y1)return 1;
    if(x0>x1){int k=x1;x1=x0;x0=k;}
    if(y0>y1){int k=y1;y1=y0;y0=k;}
    if(x1-x0>1024)return 0;
    double scale=softTex.scale/a->tw;
    double as=rotated?a->tow:a->sow,at=rotated?a->sow:a->tow;
    double ds=((rotated?c->tow:c->sow)-as)*scale/(c->x-a->x);
    double dt=((rotated?c->sow:c->tow)-at)*scale/(c->y-a->y);
    U s=soft_fixed(as*scale+(x0+0.5-a->x)*ds);
    U t=soft_fixed(at*scale+(y0+0.5-a->y)*dt);
    U sx=x1-x0>1?soft_fixed(ds):0,ty=y1-y0>1?soft_fixed(dt):0;
    soft_rows(x0,y0,x1-x0,y1-y0,s,t,sx,ty,rotated);
    return 1;
}

typedef struct {double x,y,s,t,q;} SoftPoint;
static inline void soft_point(SoftPoint *p,const Vertex *v,int vertical){
    p->x=vertical?v->y:v->x;p->y=vertical?v->x:v->y;
    p->s=v->sow*softTex.scale;p->t=v->tow*softTex.scale;p->q=v->tw;
}
/* Traverse vertical walls in columns, horizontal ones in rows. Thus
   reciprocal depth is constant along each ordinary GTA span. One
   reciprocal per span is sufficient for exact perspective. General
   projective triangles retain a per-pixel fallback. */
static void soft_triangle(const Vertex *p,const Vertex *q,const Vertex *r){
    int flat=p->tw==q->tw && p->tw==r->tw;
    int vertical=!flat && ((p->x==q->x && p->tw==q->tw) ||
                            (p->x==r->x && p->tw==r->tw) ||
                            (q->x==r->x && q->tw==r->tw));
    int w=vertical?hh:hw,h=vertical?hw:hh,stride=vertical?hw:1;
    SoftPoint pts[3],*a=pts,*b=pts+1,*c=pts+2,*tmp;
    soft_point(a,p,vertical);soft_point(b,q,vertical);soft_point(c,r,vertical);
    if(a->y>b->y){tmp=a;a=b;b=tmp;}
    if(b->y>c->y){tmp=b;b=c;c=tmp;}
    if(a->y>b->y){tmp=a;a=b;b=tmp;}
    int top=soft_first(a->y,h),end=soft_first(c->y,h);
    if(top>=end)return;
    int mid=soft_first(b->y,h);
    double bx=b->x-a->x,by=b->y-a->y,cx=c->x-a->x,cy=c->y-a->y;
    double area=bx*cy-cx*by;
    if(area==0.0)return;
    double inv=1.0/area;
#define SOFT_GRAD(f) \
    double f##x=((b->f-a->f)*cy-(c->f-a->f)*by)*inv; \
    double f##y=((c->f-a->f)*bx-(b->f-a->f)*cx)*inv
    SOFT_GRAD(s);
    SOFT_GRAD(t);
    SOFT_GRAD(q);
#undef SOFT_GRAD
    double longStep=cx/cy;
    /* Only a non-unit constant depth needs a fixed reciprocal. The
       volatile load keeps the compiler from moving the division back
       into every scanline of a flat sprite. */
    static const volatile double one=1.0;
    double constant=(flat && a->q!=1.0)?one/a->q:1.0;
    U ds=0,dt=0;
    int stepped=0;
    for(int half=0;half<2;half++){
        int lo=half?mid:top,hi=half?end:mid;
        if(lo>=hi)continue;
        SoftPoint *e=half?b:a,*f=half?c:b;
        double shortStep=(f->x-e->x)/(f->y-e->y);
        /* On a column traversal a rising y(x) reverses ownership of
           samples exactly on that edge. Retain the row traversal's
           top-left rule on joins with slopes, floors and sprites. */
        double longBias=vertical && longStep>0?0.00000002:0;
        double shortBias=vertical && shortStep>0?0.00000002:0;
        for(int y=lo;y<hi;y++){
            double dy=y+0.5-a->y;
            double xl=a->x+dy*longStep+longBias;
            double xs=e->x+(y+0.5-e->y)*shortStep+shortBias;
            int start=soft_first(area>0?xl:xs,w);
            int stop=soft_first(area>0?xs:xl,w);
            if(start>=stop)continue;
            double dx=start+0.5-a->x;
            double s=a->s+sy*dy+sx*dx,t=a->t+ty*dy+tx*dx;
            int pos=vertical?start*hw+y:y*hw+start;
            if(qx==0.0){
                double depth=flat?constant:1.0/(a->q+qy*dy);
                if(stop-start>1 && (!flat || !stepped)){
                    ds=soft_fixed(sx*depth);dt=soft_fixed(tx*depth);
                    stepped=1;
                }
                soft_span(pos,stride,stop-start,soft_fixed(s*depth),soft_fixed(t*depth),ds,dt);
            }else{
                double weight=a->q+qy*dy+qx*dx;
                for(int x=start;x<stop;x++,s+=sx,t+=tx,weight+=qx,pos+=stride){
                    if(weight<=0.0)continue;
                    double d=1.0/weight;
                    U u=soft_fixed(s*d)&softTex.maskX;
                    U v=(soft_fixed(t*d)*softTex.n)&softTex.maskY;
                    Pixel color=softTex.data[(u|v)>>SOFT_SHIFT];
                    if(color!=SOFT_KEY)softScreen[pos]=color;
                }
            }
        }
    }
}
static void dx_emit(const Vertex *vertices,int quad){
    if(dxFault || !softScreen || !softTex.data){++drops;return;}
    for(int i=0;i<3+quad;i++){
        const Vertex *p=vertices+i;
        if(!(p->tw>0.0f && p->tw<=1.0f)){++drops;return;}
    }
    triangles+=1+quad;
    unsigned short saved,roundUp;
    __asm__ volatile("fnstcw %0":"=m"(saved));
    roundUp=(saved&~0x0f00u)|0x0b00u;
    __asm__ volatile("fldcw %0"::"m"(roundUp):"memory");
    if(!quad || !soft_rectangle(vertices)){
        soft_triangle(vertices,vertices+1,vertices+2);
        if(quad)soft_triangle(vertices+2,vertices+3,vertices);
    }
    __asm__ volatile("fldcw %0"::"m"(saved):"memory");
}
