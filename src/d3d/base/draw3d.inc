/* Direct3D 6 Immediate Mode. The game supplies painter-ordered pixel
   coordinates and S/W,T/W,1/W. Keep the command history in that form
   until it reaches the device, including interpolated frames. */
typedef struct {
    IDirectDrawSurface4 *surface;
    IDirect3DTexture2 *texture;
    int side;
} DxTile;
static DxTile dxTiles[sizeof(slots)/sizeof(slots[0])];
static DDPIXELFORMAT dxFormat;
static int dxCount,dxLimit[5],dxManaged,dxSmallest;
static int dxScene,dxWanted=-1,dxCurrent=-1;

typedef struct {
    float x,y,z,rhw;
    U diffuse,specular;
    float u,v;
} DxTL;
_Static_assert(sizeof(DxTL)==32 && D3DFVF_TLVERTEX==0x1c4,"D3D6 TL vertex format");
enum { DX_BATCH=192 };
static DxTL dxList[DX_BATCH];
static int dxUsed;

static HRESULT CALLBACK dx_format(DDPIXELFORMAT *f,void *data){
    (void)data;
    U mask=DDPF_RGB|DDPF_ALPHAPIXELS;
    if((f->dwFlags&mask)==mask && !(f->dwFlags&DDPF_FOURCC) && f->dwRGBBitCount==16){
        if(f->dwRBitMask==0x7c00 && f->dwGBitMask==0x03e0 &&
           f->dwBBitMask==31 && f->dwRGBAlphaBitMask==0x8000){
            dxFormat=*f;
            return D3DENUMRET_CANCEL;
        }
        if(f->dwRBitMask==0x0f00 && f->dwGBitMask==0x00f0 &&
           f->dwBBitMask==15 && f->dwRGBAlphaBitMask==0xf000)dxFormat=*f;
    }
    return D3DENUMRET_OK;
}
static int dx_draw_init(void){
    const D3DPRIMCAPS *tri=&caps3d.dpcTriCaps;
    dxUsed=dxScene=0;dxWanted=dxCurrent=-1;
    dxFormat.dwSize=0;
    HRESULT hr=IDirect3DDevice3_EnumTextureFormats(dev,dx_format,NULL);
    if(FAILED(hr)){dx_fail("EnumTextureFormats",hr);return 0;}
    if(!dxFormat.dwSize){
        logtxt("Missing A1R5G5B5 or A4R4G4B4 texture support.\r\n");
        return 0;
    }
    if((caps3d.dwMaxTextureWidth && caps3d.dwMaxTextureWidth<128) ||
       (caps3d.dwMaxTextureHeight && caps3d.dwMaxTextureHeight<128) ||
       caps3d.dwMinTextureWidth>128 || caps3d.dwMinTextureHeight>128){
        logtxt("Hardware cannot use the required 128x128 texture size.\r\n");
        return 0;
    }
    dxSmallest=8;
    while((U)dxSmallest<caps3d.dwMinTextureWidth ||
          (U)dxSmallest<caps3d.dwMinTextureHeight)dxSmallest*=2;
    if(!(tri->dwTextureCaps&D3DPTEXTURECAPS_PERSPECTIVE)){
        logtxt("Hardware lacks perspective-correct textures.\r\n");return 0;
    }
    U cmp=tri->dwAlphaCmpCaps;
    if(!(cmp&(D3DPCMPCAPS_GREATER|D3DPCMPCAPS_GREATEREQUAL))){
        logtxt("Hardware lacks a usable texture alpha test.\r\n");return 0;
    }
    U filter=tri->dwTextureFilterCaps;
    int linear=(filter&D3DPTFILTERCAPS_LINEAR) ||
        ((filter&D3DPTFILTERCAPS_MINFLINEAR) && (filter&D3DPTFILTERCAPS_MAGFLINEAR));
    logtxt(dxFormat.dwRGBAlphaBitMask==0x8000?"Texture A1R5G5B5":"Texture A4R4G4B4");
    logtxt(linear?", bilinear.\r\n":", point sampling.\r\n");
#define DX_RS(name,value) do{hr=IDirect3DDevice3_SetRenderState(dev,D3DRENDERSTATE_##name,(value)); \
    if(FAILED(hr)){dx_fail("Render state " #name,hr);return 0;}}while(0)
#define DX_TS(name,value) do{hr=IDirect3DDevice3_SetTextureStageState(dev,0,D3DTSS_##name,(value)); \
    if(FAILED(hr)){dx_fail("Texture state " #name,hr);return 0;}}while(0)
    DX_RS(ZENABLE,FALSE);
    DX_RS(ZWRITEENABLE,FALSE);
    DX_RS(CULLMODE,D3DCULL_NONE);
    DX_RS(TEXTUREPERSPECTIVE,TRUE);
    DX_RS(ALPHABLENDENABLE,FALSE);
    DX_RS(ALPHATESTENABLE,TRUE);
    DX_RS(ALPHAFUNC,(cmp&D3DPCMPCAPS_GREATER)?D3DCMP_GREATER:D3DCMP_GREATEREQUAL);
    DX_RS(ALPHAREF,(cmp&D3DPCMPCAPS_GREATER)?128:129);
    DX_TS(COLOROP,D3DTOP_SELECTARG1);
    DX_TS(COLORARG1,D3DTA_TEXTURE);
    DX_TS(ALPHAOP,D3DTOP_SELECTARG1);
    DX_TS(ALPHAARG1,D3DTA_TEXTURE);
    DX_TS(ADDRESS,D3DTADDRESS_WRAP);
    DX_TS(MAGFILTER,linear?D3DTFG_LINEAR:D3DTFG_POINT);
    DX_TS(MINFILTER,linear?D3DTFN_LINEAR:D3DTFN_POINT);
    DX_TS(MIPFILTER,D3DTFP_NONE);
#undef DX_RS
#undef DX_TS
    return 1;
}

/* Only concatenate adjacent primitives that share one texture. The
   native game order, including overlaps and transparency, is final. */
static void dx_flush(void){
    int n=dxUsed;
    dxUsed=0;
    if(!n || dxFault)return;
    HRESULT hr;
    if(!dxScene){
        hr=IDirect3DDevice3_BeginScene(dev);
        if(FAILED(hr)){dx_fail("BeginScene",hr);return;}
        dxScene=1;
    }
    if(dxWanted!=dxCurrent){
        hr=IDirect3DDevice3_SetTexture(dev,0,dxTiles[dxWanted].texture);
        if(FAILED(hr)){dx_fail("SetTexture",hr);return;}
        dxCurrent=dxWanted;
    }
    hr=IDirect3DDevice3_DrawPrimitive(dev,D3DPT_TRIANGLELIST,D3DFVF_TLVERTEX,
        dxList,n,D3DDP_DONOTCLIP|D3DDP_DONOTLIGHT|D3DDP_DONOTUPDATEEXTENTS);
    if(FAILED(hr))dx_fail("DrawPrimitive",hr);
}
static int dx_end(void){
    dx_flush();
    if(dxScene){
        dxScene=0;
        HRESULT hr=IDirect3DDevice3_EndScene(dev);
        if(FAILED(hr) && !dxFault)dx_fail("EndScene",hr);
    }
    return !dxFault;
}
static void dx_draw_free(void){
    dx_end();
    if(dev && dxCurrent>=0)IDirect3DDevice3_SetTexture(dev,0,NULL);
    dxCurrent=dxWanted=lastTexture=-1;
    while(dxCount){
        DxTile *a=dxTiles+--dxCount;
        IDirect3DTexture2_Release(a->texture);
        IDirectDrawSurface4_Release(a->surface);
        a->texture=NULL;
        a->surface=NULL;
    }
}
static void dx_bind(int i){
    if(dxWanted!=i){dx_flush();dxWanted=i;}
}
static inline void dx_empty_desc(DDSURFACEDESC2 *d){
    void *out=d;U n=sizeof(*d)/4;
    __asm__ volatile("rep stosl" : "+D"(out), "+c"(n) : "a"(0u) : "memory");
    d->dwSize=sizeof(*d);
}
/* DX6 manages residency of the surfaces actually used. The first five
   surfaces guarantee one live slot per pool. Subsequent misses may grow
   their own pool up to its original budget, then reuse its LRU tail.
   If allocation stops earlier, keep the existing nonempty pool. */
static HRESULT dx_add_tile(Pool *pool,int managed){
    if((U)dxCount>=sizeof(dxTiles)/sizeof(dxTiles[0]))return DDERR_OUTOFMEMORY;
    int logical=pool->size;
    int side=logical<dxSmallest?dxSmallest:logical;
    DDSURFACEDESC2 d;
    dx_empty_desc(&d);
    d.dwFlags=DDSD_CAPS|DDSD_WIDTH|DDSD_HEIGHT|DDSD_PIXELFORMAT;
    d.ddsCaps.dwCaps=DDSCAPS_TEXTURE|(managed?0:DDSCAPS_VIDEOMEMORY);
    d.ddsCaps.dwCaps2=managed?DDSCAPS2_TEXTUREMANAGE:0;
    d.dwWidth=d.dwHeight=side;
    d.ddpfPixelFormat=dxFormat;
    IDirectDrawSurface4 *surface=NULL;
    HRESULT hr=IDirectDraw4_CreateSurface(dd,&d,&surface,NULL);
    if(FAILED(hr))return hr;
    IDirect3DTexture2 *texture=NULL;
    hr=IDirectDrawSurface4_QueryInterface(surface,&IID_IDirect3DTexture2,(void**)&texture);
    if(FAILED(hr)){IDirectDrawSurface4_Release(surface);return hr;}
    int i=dxCount++;
    dxTiles[i].surface=surface;
    dxTiles[i].texture=texture;
    dxTiles[i].side=side;
    Slot *s=slots+i;
    s->id=logical;
    s->src=NULL;
    s->prev=pool->tail;s->next=-1;
    if(pool->tail>=0)slots[pool->tail].next=i;else pool->head=i;
    pool->tail=i;
    ++pool->used;
    return DD_OK;
}
static int dx_pools(void){
    dx_draw_free();
    if(dxFault)return 0;
    for(int j=0;j<1024;++j){texHeads[j]=-1;tileHint[j]=0;}
    dxManaged=1;
    for(int j=0;j<5;++j){
        Pool *pool=pools+j;
        pool->head=pool->tail=-1;pool->used=0;
        dxLimit[j]=pool->count;
        HRESULT hr=dx_add_tile(pool,dxManaged);
        if(j==0 && FAILED(hr)){
            dxManaged=0;
            hr=dx_add_tile(pool,0);
        }
        if(FAILED(hr)){dx_fail("Create texture pool",hr);dx_draw_free();return 0;}
    }
    logtxt(dxManaged?"DX6 managed texture cache.\r\n":"Video memory texture cache.\r\n");
    return 1;
}
static inline void dx_grow(Pool *p){
    int j=(int)(p-pools);
    if(p->used<dxLimit[j] && slots[p->tail].src && !dxFault){
        HRESULT hr=dx_add_tile(p,dxManaged);
        if(FAILED(hr)){
            dxLimit[j]=p->used;
            logtxt("Texture cache limited at side ");number(p->size);
            logtxt(", slots ");number(p->used);logtxt(".\r\n");
        }
    }
}
static void dx_upload(int i,const Pixel *src){
    dx_flush();
    if(dxFault)return;
    HRESULT hr;
    if(dxCurrent==i){
        hr=IDirect3DDevice3_SetTexture(dev,0,NULL);
        if(FAILED(hr)){dx_fail("Unbind texture",hr);return;}
        dxCurrent=-1;
    }
    DxTile *a=dxTiles+i;
    int logical=slots[i].id,n=a->side;
    DDSURFACEDESC2 d;
    dx_empty_desc(&d);
    hr=IDirectDrawSurface4_Lock(a->surface,NULL,&d,DDLOCK_WAIT|DDLOCK_WRITEONLY,NULL);
    if(hr==DDERR_INVALIDPARAMS || hr==DDERR_UNSUPPORTED){
        dx_empty_desc(&d);
        hr=IDirectDrawSurface4_Lock(a->surface,NULL,&d,DDLOCK_WAIT,NULL);
    }
    if(FAILED(hr)){dx_fail("Lock texture",hr);return;}
    int ok=d.lpSurface && d.lPitch>=2*n && d.lPitch<=32768 &&
           (!(d.dwFlags&DDSD_WIDTH) || d.dwWidth>=(DWORD)n) &&
           (!(d.dwFlags&DDSD_HEIGHT) || d.dwHeight>=(DWORD)n) &&
           !(((uintptr_t)d.lpSurface|d.lPitch)&1) &&
           (uintptr_t)d.lpSurface<=UINTPTR_MAX-(U)(n*d.lPitch-1);
    if(ok){
        int equal=logical==n;
        int argb=dxFormat.dwRGBAlphaBitMask==0x8000;
        int scale=n/logical;
        for(int y=0;y<n;y++){
            Pixel *dst=(Pixel*)((Byte*)d.lpSurface+y*d.lPitch);
            if(argb && equal){
                U words=n>>1;
                __asm__ volatile("rep movsl" : "+S"(src), "+D"(dst), "+c"(words) : : "memory");
            }else{
                const Pixel *row=src+(y/scale)*logical;
                for(int x=0;x<n;x++){
                    U c=row[x/scale];
                    if(!argb)c=((c&0x8000)?0xf000u:0)|((c>>3)&0xf00)|((c>>2)&0xf0)|((c>>1)&15);
                    dst[x]=(Pixel)c;
                }
            }
        }
    }
    hr=IDirectDrawSurface4_Unlock(a->surface,NULL);
    if(FAILED(hr))dx_fail("Unlock texture",hr);
    else if(!ok)dx_fail("Texture pitch",DDERR_INVALIDPARAMS);
}

/* The HAL takes screen-space TL vertices. Clip the two original
   triangles independently to preserve their diagonal. Interpolate the
   projective quantities linearly at the screen edges before recovering
   normalised texture coordinates. D3D's pixel centres are integers. */
typedef struct {float x,y,s,t,q;} DxClip;
static inline void dx_vertex(DxTL *v,const DxClip *p){
    v->x=p->x;
    v->y=p->y;
    v->z=0.5f;
    v->rhw=p->q;
    v->diffuse=0xffffffffu;
    v->specular=0;
    float scale=(1.0f/256.0f);
    if(p->q!=1.0f)scale/=p->q;
    v->u=p->s*scale;
    v->v=p->t*scale;
}
static inline void dx_copy_tl(DxTL *to,const DxTL *from){
    __builtin_memcpy(to,from,sizeof(*to));
}
static inline float dx_axis(const DxClip *p,int edge){return edge<2?p->x:p->y;}
static inline void dx_copy_clip(DxClip *to,const DxClip *from){
    __builtin_memcpy(to,from,sizeof(*to));
}
static __attribute__((noinline)) void dx_clip(const DxClip *a,const DxClip *b,
                                              const DxClip *c,U mask){
    /* A triangle gains at most one vertex per cut. */
    DxClip storage[2][8], *p=storage[0], *out=storage[1];
    dx_copy_clip(p,a);dx_copy_clip(p+1,b);dx_copy_clip(p+2,c);
    int n=3;
    for(int e=0;e<4;e++){
        if(!(mask&(1u<<e)))continue;
        float boundary=(e&1)?(float)(e==1?hw:hh)-0.5f:0.0f;
        int cnt=0;
        const DxClip *prev=p+n-1;
        float r=dx_axis(prev,e)-boundary;
        for(int j=0;j<n;j++){
            const DxClip *next=p+j;
            float s=dx_axis(next,e)-boundary;
            /* Strict crossing avoids duplicating vertices on the plane.
               Use a consistent direction when two edges coincide. */
            if((r<0 && s>0) || (r>0 && s<0)){
                const DxClip *lo=r<0?prev:next;
                const DxClip *hi=r<0?next:prev;
                float k=r<0?r/(r-s):s/(s-r);
                DxClip *d=out+cnt++;
                d->x=e<2?boundary:lo->x+k*(hi->x-lo->x);
                d->y=e<2?lo->y+k*(hi->y-lo->y):boundary;
                d->s=lo->s+k*(hi->s-lo->s);
                d->t=lo->t+k*(hi->t-lo->t);
                d->q=lo->q+k*(hi->q-lo->q);
            }
            if((e&1)?s<=0:s>=0)dx_copy_clip(out+cnt++,next);
            prev=next;r=s;
        }
        if(cnt<3)return;
        DxClip *swap=p;p=out;out=swap;n=cnt;
    }
    if(dxUsed+3*(n-2)>DX_BATCH)dx_flush();
    if(dxFault)return;
    DxTL *first=dxList+dxUsed;
    dx_vertex(first,p);
    dx_vertex(first+1,p+1);
    for(int j=2;j<n;j++){
        DxTL *v=dxList+dxUsed;
        if(j>2){dx_copy_tl(v,first);dx_copy_tl(v+1,v-1);}
        dx_vertex(v+2,p+j);
        dxUsed+=3;
    }
}
static void dx_emit(const Vertex *verts,int quad){
    if(dxFault || dxWanted<0){++drops;return;}
    triangles+=1+quad;
    DxClip p[4];
    U mask[4],any=0;
    float xMax=(float)hw-0.5f,yMax=(float)hh-0.5f;
    for(int i=0;i<3+quad;i++){
        const Vertex *v=verts+i;
        /* A zero reciprocal is never a valid projected texture point. */
        if(!(v->tw>0.0f && v->tw<=1.0f)){++drops;return;}
        float x=v->x-0.5f,y=v->y-0.5f;
        p[i].x=x;p[i].y=y;p[i].s=v->sow;p[i].t=v->tow;p[i].q=v->tw;
        mask[i]=(x<0?1:x>xMax?2:0)|(y<0?4:y>yMax?8:0);
        any|=mask[i];
    }
    if(any){
        if(!(mask[0]&mask[1]&mask[2]))
            dx_clip(p,p+1,p+2,mask[0]|mask[1]|mask[2]);
        if(quad && !(mask[2]&mask[3]&mask[0]))
            dx_clip(p+2,p+3,p,mask[2]|mask[3]|mask[0]);
        return;
    }
    if(dxUsed+6>DX_BATCH)dx_flush();
    if(dxFault)return;
    DxTL *d=dxList+dxUsed;
    dx_vertex(d,p);dx_vertex(d+1,p+1);dx_vertex(d+2,p+2);
    dxUsed+=3;
    if(quad){
        dx_copy_tl(d+3,d+2);dx_vertex(d+4,p+3);dx_copy_tl(d+5,d);
        dxUsed+=3;
    }
}
