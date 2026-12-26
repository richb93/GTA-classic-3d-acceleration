#ifdef GTA_D3D_WALLS
/* Seven projected layers share eight possible depths. Each entry holds
   1/W and the two texel coordinates divided by W, with both signs.
   Compute the products before rounding to float, as in the x87 loop. */
typedef struct {float inv,st[4];} WallDepth;
#define DEPTH(z) {1.0/(z),{0.5/(z),254.5/(z),-0.5/(z),-254.5/(z)}}
static const WallDepth depths[]={
    DEPTH(64), DEPTH(128), DEPTH(192), DEPTH(256),
    DEPTH(320), DEPTH(384), DEPTH(448), DEPTH(512)
};
#undef DEPTH

/* Copy cached IEEE-754 values directly without pushing them through the
   x87 stack. The constant-size copies compile to plain 32-bit moves. */
static inline void copy_float(float *to,const float *from){
    __builtin_memcpy(to,from,sizeof(float));
}
static inline void wall_vertex(Vertex *dst, const WallDepth *d,
                               const unsigned char *st)
{
    copy_float(&dst->oow,&d->inv);
    copy_float(&dst->tw,&d->inv);
    copy_float(&dst->sow,&d->st[st[0]]);
    copy_float(&dst->tow,&d->st[st[1]]);
}

/* On x86 read the signed low half-word straight from the caller's argument.
   This gives the same int16-to-float conversion without stack temporaries. */
static inline float wall_coord(const int *arg){
    float value;
    __asm__("filds %1" : "=t"(value) : "m"(*arg));
    return value;
}

/* Normal gameplay has no scaling or screen offset. Convert each of the
   six unique positions once. The winding and depth order are independent. */
static inline void wall_fast(int vertical,const int *a,unsigned m,unsigned rot,
                             unsigned flip,unsigned z0,unsigned z1)
{
    /* UV permutations with the sign already folded into the index. */
#define UV(s,t) { {s,t,s+1,t,s+1,t+1,s,t+1}, \
                  {s,t+1,s+1,t+1,s+1,t,s,t}, \
                  {s,t+1,s,t,s+1,t,s+1,t+1} }
    static const unsigned char layout[3][3][8]={UV(0,0),UV(2,0),UV(0,2)};
#undef UV
    unsigned mirror=((rot ^ flip)&2)?1+(rot&1):0;
    const unsigned char *st=layout[mirror][m&3];
    const WallDepth *near_d=&depths[(z0>>6)-1], *far_d=&depths[(z1>>6)-1];
    const int *p=a+2+((m&4)>>1);
    const int *q=a+4-((m&4)>>1);
    /* Ordering the position stores avoids x87 stack spills across the
       horizontal/vertical branch. Both vertices share each endpoint. */
    volatile Vertex *w=v;
    if(vertical){
        w[0].x=w[3].x=wall_coord(&a[6]);
        w[1].x=w[2].x=wall_coord(&a[7]);
        w[0].y=wall_coord(&p[0]);w[1].y=wall_coord(&p[1]);
        w[2].y=wall_coord(&q[1]);w[3].y=wall_coord(&q[0]);
    }else{
        w[0].x=wall_coord(&p[0]);w[1].x=wall_coord(&p[1]);
        w[2].x=wall_coord(&q[1]);w[3].x=wall_coord(&q[0]);
        w[0].y=w[1].y=wall_coord(&a[6+((m&4)>>2)]);
        w[2].y=w[3].y=wall_coord(&a[7-((m&4)>>2)]);
    }
    wall_vertex(&v[0],near_d,st);
    wall_vertex(&v[1],vertical?far_d:near_d,st+2);
    wall_vertex(&v[2],far_d,st+4);
    wall_vertex(&v[3],vertical?near_d:far_d,st+6);
}
#endif

static inline unsigned wall_mode(int vertical,unsigned rot,unsigned flip){
    /* Rows select horizontal or vertical, columns select rotation and Y flip.
       Bit 2 reverses screen corners. The low bits select a UV permutation. */
    static const unsigned char mode[2][8] = {
        {0, 1, 2, 6, 4, 0, 6, 2},
        {0, 1, 2, 6, 1, 0, 6, 2}
    };
    return mode[vertical][rot*2+(flip&1)];
}

/* Input words are flags, tile, four edge positions and two shared positions.
   The DOS paths change the order of screen corners independently of W.
   Mirroring also uses negative UVs, so keep Direct3D texture wrapping enabled.
   Pass a block layer for an ordinary wall, or two packed unsigned depth
   values (near | far << 16) for a roof or partial-height wall. */
static void wall(int vertical, const int *a, int layer)
{
    static const unsigned char edge[4] = {2, 3, 5, 4};
    static const unsigned char uv[3][4] = {
        {0, 1, 3, 2}, {2, 3, 1, 0}, {2, 0, 1, 3}
    };
    unsigned flags = (unsigned)a[0];
    unsigned rot = (flags >> 14) & 3;
    unsigned flip = (flags >> 21) & 3;
    unsigned m = wall_mode(vertical,rot,flip);
    unsigned z0 = (unsigned)layer & 65535, z1 = (unsigned)layer >> 16;
    int i;
    if (!z1) {
        z0 = (z0 + 1) * 64;
        z1 = z0 + 64;
    }
#ifdef GTA_D3D_WALLS
    if(zoom==1 && !ox && !oy && !((z0|z1)&63) && z0-1<512 && z1-1<512){
        wall_fast(vertical,a,m,rot,flip,z0,z1);
        return;
    }
#endif
    for (i = 0; i < 4; ++i) {
        int j = (m & 4) ? 3 - i : i;
        int p = (short)a[edge[j]];
        int q = (short)a[6 + (vertical ? (j == 1 || j == 2) : (j >> 1))];
        unsigned t = uv[m & 3][i];
        float u = (t & 1) ? 254.5f : 0.5f;
        float v = (t & 2) ? 254.5f : 0.5f;
        int far_edge = vertical ? (i == 1 || i == 2) : (i >= 2);
        if ((rot ^ flip) & 2) {
            if (rot & 1) v = -v;
            else u = -u;
        }
        putv(i, vertical ? q : p, vertical ? p : q, u, v,
             (float)(far_edge ? z1 : z0));
    }
}
