/* The stock HUD has many writers. If the OS can report modified pages,
   find their rows once per game draw, before locking the Direct3D buffer.
   No page faults are handled in game code. Treat any anomaly as a request
   to scan the entire surface, including on the frame that reported it. */
enum { PAGE_BYTES=4096, PAGE_COUNT=SURFACE_WORDS/1024+2 };
_Static_assert(GUARD_WORDS*sizeof(U)==PAGE_BYTES,"guard must be one page");
typedef UINT (WINAPI *WatchFn)(DWORD,void*,SIZE_T,void**,ULONG_PTR*,DWORD*);
static WatchFn watch;
static void *written[PAGE_COUNT];
static U regionBytes, hudEpoch, touched[MAX_HEIGHT];
static int watchDisabled;
/* Native row setup replaces only the active rows. Retire the previous
   table and all three aliases before giving that storage back to Windows. */
static void release_ui(void){
    if(boundRows){
        uintptr_t *rows=(uintptr_t*)PTR(0x5f3ac8);
        for(int i=0;i<boundRows;i++)rows[i]=0;
        NUM(0x57fae4)=NUM(0x4bfa98)=NUM(0x737034)=0;
        boundRows=0;
    }
    if(ui)VirtualFree(ui-GUARD_WORDS,0,MEM_RELEASE);
    ui=NULL;uiWords=regionBytes=0;watch=NULL;spansValid=0;
}
static U written_pages(void){
    ULONG_PTR n=PAGE_COUNT;
    DWORD granularity=0;
    U *start=ui-GUARD_WORDS;
    if(watch(WRITE_WATCH_FLAG_RESET,start,regionBytes,written,&n,&granularity) ||
       granularity!=PAGE_BYTES || n>regionBytes/PAGE_BYTES)return ~0u;
    return (U)n;
}
static int probe_pages(void){
    volatile U *p=ui-GUARD_WORDS;
    if(written_pages()==~0u)return 0;
    /* Test a real write, an untouched gap and the reset operation. */
    p[0]=1;p[regionBytes/4-1]=2;
    if(written_pages()!=2)return 0;
    uintptr_t first=(uintptr_t)p,last=first+regionBytes-PAGE_BYTES;
    if(!(((uintptr_t)written[0]==first && (uintptr_t)written[1]==last) ||
         ((uintptr_t)written[1]==first && (uintptr_t)written[0]==last)))return 0;
    return written_pages()==0;
}
static void disable_watch(void){
    watch=NULL;watchDisabled=1;
    logtxt("HUD page tracking unavailable. Scanning complete rows.\r\n");
}
static int prepare_surface(U words,int track){
    if(ui && uiWords==words)return 1;
    release_ui();
    if(!words || words>SURFACE_WORDS)return 0;
    regionBytes=((words*4+4095)&~4095u)+PAGE_BYTES*2;
    DWORD alloc=MEM_RESERVE|MEM_COMMIT;
    U *p=NULL;
    if(track && !watchDisabled){
        HMODULE kernel=GetModuleHandleA("KERNEL32.DLL");
        if(kernel)watch=(WatchFn)(uintptr_t)GetProcAddress(kernel,"GetWriteWatch");
        if(watch && ini[0] && !GetPrivateProfileIntA("Video","HUDWatch",1,ini))
            watch=NULL;
        if(watch)p=VirtualAlloc(NULL,regionBytes,alloc|MEM_WRITE_WATCH,PAGE_READWRITE);
        if(!p){watchDisabled=1;watch=NULL;}
    }
    if(!p)p=VirtualAlloc(NULL,regionBytes,alloc,PAGE_READWRITE);
    if(!p)return 0;
    ui=p+GUARD_WORDS;uiWords=words;
    if(watch && !probe_pages())disable_watch();
    if(track)logtxt(watch?"HUD: page tracking.\r\n":"HUD: full scan.\r\n");
    arm_edges(ui,words);
    return 1;
}
static int prepare_ui(void){
    return prepare_surface((U)width*height*(bits==32?4:2)/4,bits==16);
}
static int changed_rows(void){
    if(!watch)return 0;
    /* Re-store the existing guard word as a heartbeat. Do not conceal
       guard corruption. Both clears and new HUD writes count as changes. */
    volatile U *p=ui-GUARD_WORDS;
    *p=*p;
    U n=written_pages();
    if(n==~0u || !n){disable_watch();return 0;}
    if(++hudEpoch==0){
        for(int i=0;i<MAX_HEIGHT;i++)touched[i]=0;
        hudEpoch=1;
    }
    int guard=0, dense=n>regionBytes/(2*PAGE_BYTES);
    U stride=(U)width*2;
    for(U i=0;i<n;i++){
        U offset=(U)((uintptr_t)written[i]-(uintptr_t)p);
        if(offset>=regionBytes || (offset&4095)){disable_watch();return 0;}
        if(!offset){guard=1;continue;}
        if(dense)continue;
        offset-=PAGE_BYTES;
        if(offset>=uiWords*4)continue;
        U y=offset/stride,last=(offset+4095)/stride;
        if(last>=(U)height)last=height-1;
        do {touched[y]=hudEpoch;}while(++y<=last);
    }
    if(!guard){disable_watch();return 0;}
    return !dense;
}

/* Skip eight transparent pairs at a time. Keep the marker in a register,
   use aligned dword comparisons and a single pointer increment for the
   common all-transparent case. The caller only supplies whole groups. */
static inline const U *find_ink(const U *src,const U *end){
    __asm__ volatile(
        "1: cmpl %2,0(%0)\n\tjne 2f\n\t"
        "cmpl %2,4(%0)\n\tjne 2f\n\t"
        "cmpl %2,8(%0)\n\tjne 2f\n\t"
        "cmpl %2,12(%0)\n\tjne 2f\n\t"
        "cmpl %2,16(%0)\n\tjne 2f\n\t"
        "cmpl %2,20(%0)\n\tjne 2f\n\t"
        "cmpl %2,24(%0)\n\tjne 2f\n\t"
        "cmpl %2,28(%0)\n\tjne 2f\n\t"
        "addl $32,%0\n\tcmpl %1,%0\n\tjb 1b\n2:"
        : "+&r"(src) : "r"(end),"r"(0xfafafafau) : "cc","memory");
    return src;
}
static void composite565(int reuse,int sparse) {
    const U mark=0xfafafafau;
    for(int y=0;y<height;y++){
        if(sparse && touched[y]!=hudEpoch){
            leftEdge[y]=rightEdge[y]=0;
            continue;
        }
        const U *row=ui+y*(width/2);
        const U *s=row+(reuse?leftEdge[y]/2:0);
        const U *end=row+(reuse?rightEdge[y]/2:width/2);
        volatile U *dst=(volatile U*)((Byte*)lfb.ptr+lfb.pitch*y);
        int lo=width,hi=0;
        while(s<end){
            s=find_ink(s,end);
            if(s==end)break;
            int x=(int)(s-row)*2;
            if(!hi)lo=x;
            hi=x+16;
            volatile U *d=dst+x/2;
            for(int j=0;j<8;j++){
                U pair=s[j];
                if(pair==mark)continue;
                if((Pixel)pair==0xfafa)((volatile Pixel*)(d+j))[1]=(Pixel)(pair>>16);
                else if((pair>>16)==0xfafa)((volatile Pixel*)(d+j))[0]=(Pixel)pair;
                else d[j]=pair;
            }
            s+=8;
        }
        if(!reuse){leftEdge[y]=(unsigned short)lo;rightEdge[y]=(unsigned short)hi;}
    }
    spansValid=1;
}
