/* Disk tracks emulate the game's Red Book timeline in milliseconds. No
   changes to GTA's random starts, station table, fades or radio selection.
   For CD, forward to the original Miles imports. For files, use one voice
   in the already-open Miles driver, including on single-client Win9x VxDs. */
#define GAMEBYTE(va) (*(Byte*)PTR(va))
#define MSS(va,ret,...) (*(ret (WINAPI **)(__VA_ARGS__))PTR(va))
#define HDIG ((U)NUM(0x57f6f4))
#define DISC ((U)(uintptr_t)&tracks)
/* The first track contains data. The London adapter supplies its own
   directory and final audio track for both expansion packs. */
#define MUSIC_DIR "GTAMUSIC"
enum { MAX_TRACK=11, CHUNK=65536, VOICES=18 };
typedef struct { U start,end; } Track;
static Track tracks[MAX_TRACK+1];
static U current_track, track_offset, bytes_sent, bytes_sec, voice;
static U music_gain=127,effects_gain=127,silent_start;
static int source=-1,probing,cd_dirty,draining,mixing;
static U (WINAPI *read_vol)(U);
static U (WINAPI *read_master)(U);
static int (WINAPI *ready)(U);
static void (WINAPI *queue_audio)(U,int,void *,U);
static int (WINAPI *buffer_info)(U,U *,U *,U *,U *);
/* Miles retains pointers to both slots until its sample is released.
   Allocate once per playing disk track, never from the refill loop. */
static Byte (*blocks)[CHUNK];
static U effects[VOICES],levels[VOICES],effect_count;
static int music_source(void);
static int bind_audio(void) {
    if(buffer_info)return 1;
    HMODULE dll=GetModuleHandleA("MSS32.DLL");
    if(!dll)return 0;
#define GET(fn,sym) fn=(__typeof__(fn))(uintptr_t)GetProcAddress(dll,sym);if(!fn)return 0
    GET(read_vol,"_AIL_sample_volume@4");
    GET(read_master,"_AIL_digital_master_volume@4");
    GET(ready,"_AIL_sample_buffer_ready@4");
    GET(queue_audio,"_AIL_load_sample_buffer@16");
    GET(buffer_info,"_AIL_sample_buffer_info@20");
#undef GET
    return 1;
}
/* The game owns every handle counted here until it tears down its driver.
   Our music voice is separate and is always released before that point. */
API U WINAPI FxAllocate(U driver) {
    U s=MSS(0x787590,U,U)(driver);
    if(s && effect_count<VOICES)effects[effect_count++]=s;
    return s;
}
static void level(U s,U v){MSS(0x787584,void,U,U)(s,v);}
/* Match the supplied Miles waveOut and DirectSound mixers. Clamp the
   signed sample level first, then truncate the product as in MSS32. */
static U sample_level(U v){
    if((int)v<0)return 0;
    return v<=127?v:127;
}
static U scale(U v){return sample_level(v)*effects_gain/127;}
static void rescale(void) {
    for(U i=0;i<effect_count;i++)level(effects[i],mixing?scale(levels[i]):levels[i]);
}
API void WINAPI FxEffect(U s,U v){
    if(mixing)for(U i=0;i<effect_count;i++)if(effects[i]==s){
        levels[i]=v;v=scale(v);break;
    }
    level(s,v);
}
API void WINAPI FxMaster(U driver,U v){
    if(!mixing){MSS(0x78760c,void,U,U)(driver,v);return;}
    effects_gain=v<=127?v:127;
    rescale();
}
static void split_levels(void) {
    effects_gain=read_master(HDIG);
    if(effects_gain>127)effects_gain=127;
    for(U i=0;i<effect_count;i++)levels[i]=read_vol(effects[i]);
    mixing=1;
    rescale();
    MSS(0x78760c,void,U,U)(HDIG,127);
}
static void join_levels(void) {
    if(!mixing)return;
    mixing=0;
    MSS(0x78760c,void,U,U)(HDIG,effects_gain);
    rescale();
}
/* Stock gameplay requests stereo 22050/8. Use CD quality for disk music
   when possible. Never change the intro format, menu request or CD mode.
   The stock caller only allocated the 16-byte PCM part of WAVEFORMATEX. */
API int WINAPI FxAudioOpen(U *driver,void *wave,U device,WAVEFORMATEX *fmt){
    typedef int (WINAPI *Open)(U *,void *,U,WAVEFORMATEX *);
    Open open=*(Open*)PTR(0x787620);
    if(fmt && fmt->wFormatTag==1 && fmt->nChannels==2 &&
       fmt->nSamplesPerSec==22050 && fmt->wBitsPerSample==8 && music_source() &&
       (!ini[0] || GetPrivateProfileIntA("Music","CDQuality",1,ini))){
        WAVEFORMATEX high={1,2,44100,176400,4,16,0};
        if(open(driver,wave,device,&high)==0){
            logtxt("Music: Miles accepted 44100 Hz, 16-bit stereo.\r\n");return 0;
        }
        logtxt("Music: retrying stock 22050 Hz, 8-bit stereo.\r\n");
    }
    return open(driver,wave,device,fmt);
}
API void WINAPI FxAudioClose(U driver) {
    /* The usual path stops music before game samples are released. Guard
       alternate driver teardown paths without touching retired game voices. */
    effect_count=0;
    if(voice)music_stop();
    MSS(0x787594,void,U)(driver);
}
API void FxEndAudio(void) {
    if(music_source())GAME(0x471070,VoidFn)();
    GAME(0x420910,VoidFn)();
}
static int track_path(char *dest,U track) {
    static const char leaf[]=MUSIC_DIR "\\Track00.wav";
    U n=0;
    while(ini[n])n++;
    /* Build from the absolute game INI path, independent of the working directory. */
    for(U i=0;i<2;i++){
        while(n && ini[n-1]!='\\' && ini[n-1]!='/')n--;
        if(!n)return 0;
        if(!i)n--;
    }
    if(n+sizeof(leaf)>MAX_PATH)return 0;
    for(U i=0;i<n;i++)dest[i]=ini[i];
    for(U i=0;i<sizeof(leaf);i++)dest[n+i]=leaf[i];
    dest[n+sizeof(leaf)-7]=(char)('0'+track/10);
    dest[n+sizeof(leaf)-6]=(char)('0'+track%10);
    return 1;
}
/* Make one decision per process, before the stock CD probe. Read only
   headers and keep the track boundaries through menu/game driver changes.
   Never publish a partial table. Playback errors stay on the chosen source. */
static int catalogue(void) {
    char path[MAX_PATH];
    U cursor=1000;
    tracks[1].start=0;tracks[1].end=cursor;
    for(U t=2;t<=MAX_TRACK;t++){
        if(!track_path(path,t)){
            logtxt("Music: using CD. Cannot resolve " MUSIC_DIR " path.\r\n");
            return 0;
        }
        U len=wav_length(path);
        if(!len || len>24*3600000u || len>0x7fffffffu-cursor){
            logtxt("Music: using CD. Missing or invalid " MUSIC_DIR "\\Track");
            if(t<10)logtxt("0");
            number(t);logtxt(".wav\r\n");
            return 0;
        }
        tracks[t].start=cursor;
        cursor+=len;
        tracks[t].end=cursor;
    }
    logtxt("Music: using " MUSIC_DIR " tracks 2 to ");number(MAX_TRACK);logtxt(".\r\n");
    return 1;
}
static int music_source(void) {
    if(source<0){
        source=catalogue();
    }
    return source;
}
static void music_stop(void) {
    if(voice){
        U s=voice;voice=0;
        MSS(0x7875f8,void,U)(s);
        MSS(0x787600,void,U)(s);
        join_levels();
    }
    if(blocks){
        VirtualFree(blocks,0,MEM_RELEASE);
        blocks=NULL;
    }
    wav_end();
    current_track=0;draining=0;bytes_sent=0;track_offset=0;bytes_sec=0;
}
static void music_pump(void){
    if(!voice || draining)return;
    for(int i=0;i<2;i++){
        int slot=ready(voice);
        if(slot<0 || slot>1)return;
        U count=wav_read(blocks[slot],CHUNK);
        bytes_sent+=count;
        /* The first filled buffer starts Miles. A single zero-length
           submission marks end of stream after the other slot drains. */
        queue_audio(voice,slot,blocks[slot],count);
        if(!count){draining=1;return;}
    }
}
static U elapsed(void) {
    if(!voice)return GetTickCount()-silent_start;
    U a=0,b=0,c=0,d=0;
    buffer_info(voice,&a,&b,&c,&d);
    U left=(b>a?b-a:0)+(d>c?d-c:0);
    U played=left<bytes_sent?bytes_sent-left:0;
    return (played/bytes_sec)*1000+(played%bytes_sec)*1000/bytes_sec;
}
static int begin_track(U t,U at){
    char path[MAX_PATH];
    if(!music_source() || !track_path(path,t))return 0;
    if(!GAMEBYTE(0x4bf908) || !HDIG || !bind_audio()){
        logtxt("Music: Miles digital driver unavailable.\r\n");return 0;
    }
    if(!wav_begin(path,at))return 0;
    blocks=VirtualAlloc(NULL,2*sizeof(*blocks),MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
    if(!blocks){
        logtxt("Music: not enough memory for Miles buffers.\r\n");
        wav_end();return 0;
    }
    voice=MSS(0x787590,U,U)(HDIG);
    if(!voice){logtxt("Music: no free Miles voice.\r\n");music_stop();return 0;}
    split_levels();
    U type=(wav_channels==2?2:0)+(wav_bits==16);
    MSS(0x787588,void,U,U,U)(voice,type,wav_bits==16);
    MSS(0x787608,void,U,U)(voice,wav_rate);
    MSS(0x787604,void,U,U)(voice,64);
    MSS(0x787580,void,U,U)(voice,1);
    level(voice,music_gain);
    bytes_sec=wav_rate*wav_channels*(wav_bits/8);
    music_pump();
    if(!bytes_sent){music_stop();return 0;}
    return 1;
}
/* Only probe the physical CD mixer on a CD launch. */
API void FxProbe(void){
    setup();
    if(!music_source()){
        probing=1;
        GAME(0x471e80,VoidFn)();
        probing=0;
    }
}
API U WINAPI FxOpen(U drive){
    if(!music_source()){
        U h=MSS(0x7875b8,U,U)(drive);
        cd_dirty=0;
        if(h && !probing)NUM(0x4c1a38)=(int)MSS(0x7875ac,U,U)(h);
        return h;
    }
    music_stop();
    music_gain=GAMEBYTE(0x4c0248);
    if(music_gain>127)music_gain=127;
    return DISC;
}
API void WINAPI FxClose(U h){
    if(h==DISC)music_stop();
    else if(h){
        /* A CD can be ejected or rejected. Restore its mixer while we
           still own the handle and never let the exit path reuse it. */
        U saved_volume=(U)NUM(0x4c1a38);
        if(cd_dirty && saved_volume<=127)MSS(0x7875b0,U,U,U)(h,saved_volume);
        cd_dirty=0;
        MSS(0x7875c4,void,U)(h);
    }
    if((U)NUM(0x678df0)==h)NUM(0x678df0)=0;
}
API U WINAPI FxTracks(U h) {
    return h==DISC?MAX_TRACK:MSS(0x7875c8,U,U)(h);
}
API void WINAPI FxInfo(U h,U t,U *start,U *end){
    if(h!=DISC){MSS(0x7875cc,void,U,U,U*,U*)(h,t,start,end);return;}
    if(t>MAX_TRACK)t=0;
    *start=tracks[t].start;*end=tracks[t].end;
}
API U WINAPI FxPosition(U h){
    if(h!=DISC)return h?MSS(0x787570,U,U)(h):0;
    if(!current_track)return 0;
    Track *tr=&tracks[current_track];
    U pos=track_offset+elapsed();
    return pos<tr->end-tr->start?tr->start+pos:tr->start;
}
API U WINAPI FxStatus(U h){
    if(h!=DISC)return h?MSS(0x7875bc,U,U)(h):0;
    if(!current_track)return 3;
    if(voice){
        music_pump();
        if(MSS(0x7875f4,U,U)(voice)!=2)return 1;
    }else if(elapsed()+track_offset<tracks[current_track].end-tracks[current_track].start)return 1;
    music_stop();return 3;
}
API U WINAPI FxStop(U h){
    if(h!=DISC)return h?MSS(0x7875c0,U,U)(h):0;
    music_stop();return 3;
}
API U WINAPI FxPlay(U h,U from,U to){
    if(h!=DISC)return h?MSS(0x7875b4,U,U,U,U)(h,from,to):0;
    music_stop();
    /* All original play sites pass the selected track's exclusive end.
       Use it to identify the intended station even at a seek boundary. */
    for(U t=2;t<=MAX_TRACK;t++)if(to==tracks[t].end){
        U offset=(from>=tracks[t].start && from<to)?from-tracks[t].start:0;
        int ok=begin_track(t,offset);
        if(!ok && offset){offset=0;ok=begin_track(t,0);}
        if(!ok)silent_start=GetTickCount();
        current_track=t;track_offset=offset;
        logtxt(ok?"Music: playing track ":"Music: missing or unplayable track ");
        number(t);logtxt(" at ");number(offset);logtxt(" ms.\r\n");
        return 1;
    }
    logtxt("Music: unrecognised track boundary.\r\n");
    return 0;
}
API U WINAPI FxVolume(U h,U value){
    if(h!=DISC && !music_source()){
        if(!h)return 0;
        cd_dirty=1;
        return MSS(0x7875b0,U,U,U)(h,value);
    }
    if(value<=127)music_gain=value;
    if(voice)level(voice,music_gain);
    return music_gain;
}
#undef MUSIC_DIR
#undef GAMEBYTE
#undef MSS
#undef HDIG
#undef DISC
