/* File integrity for the fixed-size PE images. All supported files contain
   whole 64-byte blocks and are well below 512 MiB. No CryptoAPI or CRT needed. */
static DWORD ror(DWORD x, unsigned n) { return (x >> n) | (x << (32 - n)); }
static void sha_block(DWORD *h, const BYTE *p) {
    static const DWORD k[64] = {
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
    };
    DWORD w[64],a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],z=h[7];
    for(unsigned i=0;i<16;i++) w[i]=__builtin_bswap32(word32(p+4*i));
    for(unsigned i=16;i<64;i++){
        DWORD x=w[i-15],y=w[i-2];
        w[i]=w[i-16]+(ror(x,7)^ror(x,18)^(x>>3))+w[i-7]+(ror(y,17)^ror(y,19)^(y>>10));
    }
    for(unsigned i=0;i<64;i++){
        DWORD t=z+(ror(e,6)^ror(e,11)^ror(e,25))+(g^(e&(f^g)))+k[i]+w[i];
        DWORD u=(ror(a,2)^ror(a,13)^ror(a,22))+((a&b)|(c&(a|b)));
        z=g; g=f; f=e; e=d+t; d=c; c=b; b=a; a=t+u;
    }
    h[0]+=a; h[1]+=b; h[2]+=c; h[3]+=d;
    h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=z;
}

static BOOL verified(const BYTE *data,DWORD n,const BYTE *expected) {
    if(!n || (n&63) || n>=0x20000000) return FALSE;
    DWORD h[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    for(DWORD i=0;i<n;i+=64) sha_block(h,data+i);
    BYTE pad[64];
    pad[0]=0x80;
    for(unsigned i=1;i<60;i++) pad[i]=0;
    DWORD len=__builtin_bswap32(n*8);
    __builtin_memcpy(pad+60,&len,4);
    sha_block(h,pad);
    for(unsigned i=0;i<8;i++)
        if(__builtin_bswap32(h[i])!=word32(expected+4*i)) return FALSE;
    return TRUE;
}
