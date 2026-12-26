/* The debug C overlay consumes no game label slots. renderFrames includes
   both normal Direct3D swaps and F8 replays. Sample at the same point in
   consecutive game draws, before the current tick's swaps are submitted. */
static char fpsText[11]="FPS --.-";
static U fpsStart, fpsFrames;
static void sample_fps(void){
    U now=GetTickCount(), elapsed=now-fpsStart;
    if(fpsLive && elapsed<1000)return;
    U count=renderFrames-fpsFrames;
    char *p=fpsText+4;
    if(!fpsLive || elapsed>3000 || count>400000){
        *p++='-';*p++='-';*p++='.';*p++='-';
    } else {
        U tenths=(count*10000u+elapsed/2)/elapsed;
        if(tenths>99999)tenths=99999;
        for(U place=10000;place>1;place/=10)
            if(tenths>=place || place==10)*p++=(char)('0'+tenths/place%10);
        *p++='.';*p++=(char)('0'+tenths%10);
    }
    *p=0;
    fpsLive=1;fpsStart=now;fpsFrames=renderFrames;
}

/* Read the same in-memory SUB font and bank 1 as the C labels. Using
   read-only glyphs leaves the game's current font and palette untouched.
   Never retain game or Direct3D pointers across draws. */
typedef struct __attribute__((packed)) {
    Byte width;
    const Byte *pixels;
} FpsGlyph;
typedef struct {
    Byte count,height;
    unsigned short first;
    U mode,extra;
    FpsGlyph glyph[256];
} FpsFont;
_Static_assert(sizeof(FpsGlyph)==5 && sizeof(FpsFont)==0x50c,"GTA font layout");

/* The middle slot's active field is only 2-byte aligned. */
typedef struct __attribute__((packed)) {
    U active;
    Byte id,payload[0x86-5];
} FpsSlot;
_Static_assert(sizeof(FpsSlot)==0x86,"GTA label layout");
typedef const Byte *(__cdecl *HudIconFn)(int);

/* The game's normal labels advance by the font height. The two boxed
   styles use the height byte of the same sprite the game just painted.
   Its lookup only indexes the already-loaded table. This keeps the
   write-only Direct3D path independent of destination pixels. */
static int fps_label_height(Byte id,int h){
    if(id!=2 && id!=200)return h;
    int n=*(const unsigned short*)PTR(0x5f3a4c) + NUM(0x4c1790);
    n+=id==2 ? 1 : NUM(0x4c1794)+2;
    if((U)n>32767u)return height;
    const Byte *icon=GAME(0x4360a0,HudIconFn)(n);
    return icon && icon[1] ? icon[1] : height;
}

static void draw_fps(void){
    const FpsFont *font=*(const FpsFont* const*)PTR(0x4c17c0);
    const Byte *pal=*(const Byte* const*)PTR(0x5f393c);
    if(!font || !pal || bits!=16 || font->mode || font->first!=33 ||
       font->count<='n'-33 || !font->height || font->height>34){
        fpsLive=0;
        return;
    }
    sample_fps();
    const FpsGlyph *glyph[sizeof(fpsText)];
    int length=0,span=0,h=font->height;
    for(const char *s=fpsText;*s;++s){
        const FpsGlyph *g=&font->glyph[(*s==' '?'n':*s)-33];
        if(!g->width || !g->pixels)return;
        glyph[length++]=g;
        span+=g->width;
    }
    if(span>width)return;
    int x=(width-span)/2;
    int scale=*(const Byte*)PTR(0x4c17d0);
    int y=*(const Byte*)PTR(0x672a74)?10*scale:0;
    const FpsSlot *slots=(const FpsSlot*)PTR(0x677d5c);
    for(int i=0;i<3;i++)if(slots[i].active)
        y+=(hudLocked ? fps_label_height(slots[i].id,h) : h)+2;
    int stride=hudLocked ? lfb.pitch/2 : width;
    volatile Pixel *surface=hudLocked ? (volatile Pixel*)lfb.ptr : (Pixel*)ui;
    if(!surface || stride<width)return;
    /* Only the RAM overlay has a readable transparent marker. */
    for(int attempt=0;attempt<4 && y+h<=height/2;attempt++,y+=h+2){
        volatile Pixel *dest=surface+y*stride+x;
        if(!hudLocked){
            int row=0;
            for(;row<h;row++){
                const volatile Pixel *line=dest+row*stride;
                int k=0;
                while(k<span && line[k]==0xfafa)++k;
                if(k!=span)break;
            }
            if(row!=h)continue;
        }
        for(int i=0;i<length;i++){
            int w=glyph[i]->width;
            if(fpsText[i]!=' '){
                const Byte *src=glyph[i]->pixels;
                for(int j=0;j<h;j++){
                    volatile Pixel *line=dest+j*stride;
                    for(int k=0;k<w;k++){
                        U index=*src++;
                        if(index)line[k]=*(const Pixel*)(pal+(index<<8));
                    }
                }
            }
            dest+=w;
        }
        return;
    }
}
