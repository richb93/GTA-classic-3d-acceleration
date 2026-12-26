/* Render interpolation for single-player only. The game owns the clock,
   input, object state and sound. This code never invokes a second game draw.
   Commands exist only from FxDraw to the next FxPresent. Only positions
   and comparison keys survive as history. */
enum { MAX_COMMANDS=6144, HASH_SIZE=4096, MUTABLE_BYTES=256*1024 };
static U rateMode, renderTicks, renderFrames, extraFrames, matched, overflows, segmentStart;
static int fpsLive;
static Byte recording;
static int sceneReady, timed, full;
static U actorKey, tileSlice, part, kind, used, scratchUsed, history;
static U mapSite, scratchPose, recovered;
static int tileX,tileY;
typedef struct {
    U key,tag;
    short xy[8];
    unsigned short link;
} Position;
typedef struct {
    Position pos[MAX_COMMANDS];
    unsigned short hash[HASH_SIZE];
} History;
/* Each projection bank is separable. Only one X per column and one
   Y per row are needed to recover a wall hidden on the previous tick. */
typedef struct {
    int ox,oy,w,h;
    int x[65],y[65];
} Grid;
static Grid projection[2][7];
typedef struct {
    const Byte *src, *copy;
    const U *pal;
    U sprite,changes;
    Byte w,h,cut,vertices;
    unsigned short slot,previous;
    float uvw[4][3];
} Command;
static History poses[2];
static Command commands[MAX_COMMANDS];
static Byte snapshots[MUTABLE_BYTES];
static int boundSlot, mutableSource;
static double interval, nextSwap, target, tickStart, drawCost;
#define GAME_STEP (3000.0/70.0)
static const char *const modesF8[4]={"Frame rate: Original","Frame rate: 30 FPS",
                                    "Frame rate: 60 FPS","Frame rate: Uncapped"};
static void save_rate(void);
static int single_player(void) {
    return NUM(0x657c4c)==1 && NUM(0x657c64)==1 && NUM(0x4c2dd0)!=2;
}
static void reset_motion(void) {
    recording=sceneReady=timed=0;
    actorKey=tileSlice=used=0;
    drawCost=0;
}
static void report_motion(void) {
    fpsLive=0;
    if (!renderTicks) return;
    U elapsed=(U)GetTickCount()-segmentStart;
    logtxt("F8 ticks ");number(renderTicks);logtxt("  swaps ");number(renderFrames);
    logtxt("  extra ");number(extraFrames);logtxt("  matches ");number(matched);
    logtxt("  grid matches ");number(recovered);
    logtxt("  list limits ");number(overflows);logtxt("  elapsed ms ");number(elapsed);logtxt("\r\n");
    renderTicks=renderFrames=extraFrames=matched=overflows=recovered=0;
}
typedef int (__cdecl *GameKeyFn)(int);
typedef void (__cdecl *ClearLabelFn)(int);
typedef void (__cdecl *LabelFn)(const char *,int);
API int FxGameKey(int key) {
    int handled=GAME(0x46d460,GameKeyFn)(key);
    if (handled || key!=0x42) return handled;
    /* Keep the engine's speed flag on. Both counts matter if a network
       session lost a player. The normal picker retains input priority. */
    if (single_player()) {
        report_motion();
        reset_motion();
        rateMode=(rateMode+1)&3;
        GAME(0x46c1e0,ClearLabelFn)(202);
        GAME(0x46bfc0,LabelFn)(modesF8[rateMode],202);
        logtxt(modesF8[rateMode]);logtxt("\r\n");
        save_rate();
    }
    return 1;
}
typedef void *(__cdecl *BlockFn)(int,int,int);
typedef void (__cdecl *ActorFn)(void *);
#if defined(__clang__) && defined(__i386__) && defined(_WIN32)
/* Jump directly to the game lookup with the original cdecl arguments.
   Only capture X, Y and the layer/overlay part of the interpolation key
   here. Most grid lookups never emit any geometry. Pack X and Y only
   when matching a position, retaining the layer at lookup time.
   key = 1 + ((x&1023)<<14) + ((y&1023)<<4) + (z&7) + ((z!=layer)<<3).
   Only EAX, ECX and EDX are scratch registers for this calling convention. */
API __attribute__((naked)) void *FxBlock(int x,int y,int z) {
    __asm__ volatile(
        "cmpb $0,%[rec]\n\t"
        "je 1f\n\t"
        "movl 4(%%esp),%%eax\n\t"
        "movl 8(%%esp),%%ecx\n\t"
        "movl 12(%%esp),%%edx\n\t"
        "movl %%eax,%[tx]\n\t"
        "movl %%ecx,%[ty]\n\t"
        "xorl %%ecx,%%ecx\n\t"
        "cmpl %[layer],%%edx\n\t"
        "setne %%cl\n\t"
        "andl $7,%%edx\n\t"
        "leal 1(%%edx,%%ecx,8),%%eax\n\t"
        "movl %%eax,%[key]\n\t"
        "1: movl %[base],%%eax\n\t"
        "addl %[rva],%%eax\n\t"
        "jmp *%%eax"
        : [tx] "+m"(tileX), [ty] "+m"(tileY), [key] "+m"(tileSlice)
        : [rec] "m"(recording), [layer] "m"(layer), [base] "m"(base),
          [rva] "i"(0x427aa0-0x400000)
        : "eax", "ecx", "edx", "cc", "memory");
}
#else
API void *FxBlock(int x,int y,int z) {
    if (recording) {
        /* Keep the original signed positions, including the clamped
           outskirts. A lower overlay is distinct from the base pass. */
        tileSlice=1u+((U)z&7u)+((z!=layer)?8u:0u);
        tileX=x;tileY=y;
    }
    return GAME(0x427aa0,BlockFn)(x,y,z);
}
#endif
API void FxActor(void *actor) {
    actorKey=(U)(uintptr_t)actor;
    part=0;
    GAME(0x4357f0,ActorFn)(actor);
    actorKey=0;
}

/* Use a relative clock for short presentation deadlines. Miles still
   controls actual game ticks. Win95 can lack a performance counter. */
static double clock_ms(void) {
    static int clockType;
    static LARGE_INTEGER origin;
    static double multiplier;
    static U baseTime;
    LARGE_INTEGER sample,freq;
    if (!clockType) {
        baseTime=GetTickCount();
        clockType=-1;
        if (QueryPerformanceFrequency(&freq) && freq.QuadPart>0 && QueryPerformanceCounter(&origin)){
            multiplier=1000.0/(double)freq.QuadPart;
            clockType=1;
        }
    }
    if (clockType>0) {
        if (QueryPerformanceCounter(&sample))
            return (double)(sample.QuadPart-origin.QuadPart)*multiplier;
        clockType=-1;
    }
    return (double)((U)GetTickCount()-baseTime);
}
static int tick_due(void) {
    return *(volatile U*)PTR(0x6794ac)>=3;
}
static int can_smooth(void) {
    return rateMode && single_player() && *(Byte *)PTR(0x655034)
        && NUM(0x4c1a44) && NUM(0x5f3a90)==1 && !NUM(0x5f3a8c);
}
static float blend;
static float phase_at(double time) {
    double f=(time-tickStart)/GAME_STEP;
    return f<=0 ? 0.0f : f>=1 ? 1.0f : (float)f;
}
static void begin_motion(void) {
    /* Track Original as well. No per-frame clock reads for this counter. */
    if (!renderTicks) segmentStart=GetTickCount();
    ++renderTicks;
    if (!can_smooth()) {reset_motion();return;}
    double now=clock_ms();
    if (!timed || now<tickStart || now-tickStart>120.0) {
        sceneReady=0;
        nextSwap=now;
        drawCost=0;
        timed=1;
    }
    tickStart=now;
    interval=rateMode==1 ? 1000.0/30.0 : rateMode==2 ? 1000.0/60.0 : 0;
    if (!interval || nextSwap<now-interval || nextSwap>now+interval+1) nextSwap=now;
    target=nextSwap;
    blend=phase_at(target>now+drawCost ? target : now+drawCost);
    history^=1;
    History *curr=poses+history;
    for (int i=0;i<HASH_SIZE;++i) curr->hash[i]=0;
    for (int i=0;i<552;++i)residentFrom[i]=0;
    for (int i=0;i<7;++i) projection[history][i].w=0;
    scratchPose=used; /* unused tail of the preceding bank */
    used=scratchUsed=actorKey=tileSlice=part=0;
    full=0;
    recording=1;
}
static void remember_grid(U z,U bank) {
    if (z>=7 || bank>1) return;
    Grid *g=&projection[history][z];
    int w=NUM(0x5f08b0),h=NUM(0x5f08b4);
    if(w<=0 || w>64 || h<=0 || h>64) return;
    g->ox=NUM(0x5f08a8);g->oy=NUM(0x5f08ac);
    g->w=w;g->h=h;
    const int *xy=(const int*)PTR(0x57ff88)+bank*(65*65*2);
    for(int i=0;i<=w;i++)g->x[i]=xy[130*i];
    for(int i=0;i<=h;i++)g->y[i]=xy[2*i+1];
}
/* A newly visible side has no old draw command. Map its corners back
   to the same world grid points, even if the grid origin moved. Only
   accept exact current corners and a complete, bounded old footprint. */
static U recover_face(const Position *p,U vertices) {
    if (scratchPose>=MAX_COMMANDS || (U)layer>=6 || zoom!=1 || ox || oy) return 0;
    Position *q=&poses[history^1].pos[scratchPose];
    for(U j=0;j<vertices;j++) {
        int x=p->xy[2*j],y=p->xy[2*j+1];
        int dz;
        for(dz=0;dz<=1;dz++) {
            const Grid *a=&projection[history][layer+dz];
            const Grid *b=&projection[history^1][layer+dz];
            if(!a->w || !b->w) continue;
            int ix=tileX-a->ox,iy=tileY-a->oy;
            if((U)ix>=(U)a->w || (U)iy>=(U)a->h) continue;
            if(a->x[ix]!=x)ix++;
            if(a->y[iy]!=y)iy++;
            if(a->x[ix]!=x || a->y[iy]!=y) continue;
            ix+=a->ox-b->ox;iy+=a->oy-b->oy;
            if((U)ix>(U)b->w || (U)iy>(U)b->h)continue;
            int oldX=b->x[ix],oldY=b->y[iy];
            if((U)(oldX-x+96)>192u || (U)(oldY-y+96)>192u)continue;
            q->xy[2*j]=(short)oldX;q->xy[2*j+1]=(short)oldY;
            break;
        }
        if(dz==2)return 0;
    }
    ++recovered;
    return ++scratchPose;
}
static void apply_pose(const Position *p,U previous,U vertices,float fraction) {
    if (previous) {
        const Position *old=&poses[history^1].pos[previous-1];
        for(U j=0;j<vertices;j++) {
            int x=old->xy[2*j],y=old->xy[2*j+1];
            v[j].x=x+(p->xy[2*j]-x)*fraction;
            v[j].y=y+(p->xy[2*j+1]-y)*fraction;
        }
    } else {
        for(U j=0;j<vertices;j++){
            v[j].x=p->xy[2*j];v[j].y=p->xy[2*j+1];
        }
    }
}
/* Capture precedes interpolation. Both wall_coord and putv supply
   exact integer positions. No x87 rounding-mode change is necessary.
   Use a 32-bit temporary so conversion to short retains the low bits. */
static inline short recorded_coord(float x){
#if defined(__i386__)
    int n;
    __asm__("fistpl %0" : "=m"(n) : "t"(x) : "st");
    return (short)n;
#else
    return (short)(int)x;
#endif
}
static int cullMap;
static void match_position(Command *c,Position *p) {
    History *curr=&poses[history],*prev=&poses[history^1];
    if(kind>=6)p->key=actorKey;
    else p->key=tileSlice ? tileSlice+(((U)tileX&1023u)<<14)+(((U)tileY&1023u)<<4) : 0;
    /* A wall can vanish or change draw order as the camera crosses it.
       The original map call site identifies the side independently of
       the other visible faces. Only actor sprite parts use an ordinal. */
    p->tag=kind|(c->vertices<<4)|((kind>=6?part++:mapSite)<<8);
    c->previous=0;
    if (p->key) {
        U h=((p->key*2654435761u)^(p->tag*2246822519u))>>20;
        if (sceneReady) for (U ix=prev->hash[h];ix;ix=prev->pos[ix-1].link) {
            const Position *q=prev->pos+ix-1;
            if (p->key!=q->key || p->tag!=q->tag) continue;
            U j=0;
            for(;j<c->vertices*2u;j++) if ((U)(p->xy[j]-q->xy[j]+96)>192u) break;
            if (j==c->vertices*2u) {c->previous=(unsigned short)ix;++matched;}
            break;
        }
        if (!c->previous && sceneReady && kind<6)
            c->previous=(unsigned short)recover_face(p,c->vertices);
        p->link=curr->hash[h];curr->hash[h]=(unsigned short)(used+1);
    }
}

static __attribute__((noinline)) void keep_command(int quad) {
    if (full) return;
    const Slot *s=&slots[boundSlot];
    U size=(U)(s->w*s->h);
    if (used>=MAX_COMMANDS || (mutableSource && size>MUTABLE_BYTES-scratchUsed)) {
        full=1;++overflows;return;
    }
    Position *p=poses[history].pos+used;
    Command *c=commands+used;
    c->src=s->src;c->pal=s->pal;c->sprite=s->sprite_id;c->changes=s->changes;
    c->w=(Byte)s->w;c->h=(Byte)s->h;c->cut=(Byte)s->cut;
    c->slot=(unsigned short)boundSlot;c->vertices=quad?4:3;c->copy=NULL;
    /* Damage sprites can reuse the same scratch pixels before the tick
       ends. Copy only these, retaining the real LRU key for rebinding. */
    if (mutableSource) {
        Byte *out=snapshots+scratchUsed;
        c->copy=out;scratchUsed+=size;
        for(int y=0;y<s->h;y++)for(int x=0;x<s->w;x++)
            *out++=s->src[256*y+x];
    }
    for (U j=0;j<c->vertices;j++)
        __builtin_memcpy(c->uvw[j],&v[j].sow,sizeof(c->uvw[j]));
    /* At native scale map coordinates came directly from the block
       emitter, before texture lookup. Sprites may have been split. */
    if (kind>=6 || !cullMap) {
        for (U j=0;j<c->vertices;j++) {
            p->xy[2*j]=recorded_coord(v[j].x);p->xy[2*j+1]=recorded_coord(v[j].y);
        }
        match_position(c,p);
    }
    if (c->previous) apply_pose(p,c->previous,c->vertices,blend);
    ++used;
}
