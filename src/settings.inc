/* The selector supplies this process-lifetime record before any game
   or renderer callbacks. No file probing or settings reads per frame. */
typedef struct { char path[MAX_PATH]; U logEnabled,renderer; } LaunchSettings;
_Static_assert(sizeof(LaunchSettings)==268,"check select.s offsets");
static const char *ini="";
static char logPath[MAX_PATH];
static HANDLE logfile;
static int started_log;

enum { VIDEO_GLIDE=1, VIDEO_D3D=2, VIDEO_DD=4 };
static int videoPreference, videoDriver, videoNext;
static U videoMask;
static int video_current(void){return videoDriver;}
static int video_requested(void){return videoPreference;}
static unsigned video_available(void){return videoMask;}
static const char *video_name(int id){
    return id==VIDEO_GLIDE?"Glide":id==VIDEO_D3D?"Direct3D":"DirectDraw";
}
static int video_choose(int id){
    if((id!=VIDEO_GLIDE && id!=VIDEO_D3D && id!=VIDEO_DD) || !(videoMask&id))return 0;
    videoNext=id;
    return 1;
}
static void setup(void) {
    if (!base) base=(uintptr_t)GetModuleHandleA(NULL);
}
BOOL WINAPI DllMain(HINSTANCE inst,DWORD why,LPVOID reserved) {
    if(why!=DLL_PROCESS_ATTACH)return TRUE;
    setup();
    /* Only our statically linked entry gets a LaunchSettings pointer. */
    if((uintptr_t)inst==base && reserved){
        const LaunchSettings *cfg=(const LaunchSettings*)reserved;
        ini=cfg->path;
        videoPreference=cfg->renderer;
        if(cfg->logEnabled==1){
            U n=0;
            while(n<MAX_PATH && ini[n])++n;
            if(n>4 && n<MAX_PATH && ini[n-4]=='.'){
                for(U i=0;i<n-3;++i)logPath[i]=ini[i];
                logPath[n-3]='L';logPath[n-2]='O';logPath[n-1]='G';logPath[n]=0;
            }
        }
    }
    return TRUE;
}
static void logtxt(const char *s) {
    if(!logPath[0])return;
    DWORD len=0,written;
    if(!logfile){
        logfile=CreateFileA(logPath,GENERIC_WRITE,FILE_SHARE_READ,NULL,
                            started_log?OPEN_ALWAYS:CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
        if(logfile==INVALID_HANDLE_VALUE){logPath[0]=0;return;}
        if(started_log)SetFilePointer(logfile,0,NULL,FILE_END);
        started_log=1;
    }
    while(s[len])++len;
    WriteFile(logfile,s,len,&written,NULL);
}
