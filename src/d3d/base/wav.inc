/* One seekable RIFF/WAVE stream. No allocation proportional to track length.
   Red Book positions are in ms. Keep all decoder cursors in complete frames.
   All compressed audio goes through Windows ACM. PCM bypasses conversion. */
#include <mmsystem.h>
#include <mmreg.h>
#include <msacm.h>

enum { WAV_INPUT=8192, WAV_OUTPUT=65536 };
typedef struct {
    union { WAVEFORMATEX f; MPEGLAYER3WAVEFORMAT mp3; Byte raw[256]; } fmt;
    U offset,bytes,frames,block_frames;
} WavInfo;
static U wav_rate,wav_channels,wav_bits;
static WavInfo wav_info;
static HANDLE wav_file;
static U wav_bytes,wav_frames,wav_skip,wav_ready,wav_cursor;
/* PCM goes straight into the Miles slots. Only a compressed track
   needs an encoded input buffer and an intermediate PCM buffer. */
typedef struct {
    Byte input[WAV_INPUT];
    short pcm[WAV_OUTPUT/2];
} AcmBuffers;
static AcmBuffers *wav_buffers;

static int wav_fetch(HANDLE f,void *out,U n) {
    DWORD got;
    return ReadFile(f,out,n,&got,NULL) && got==n;
}
static int wav_seek(HANDLE f,U p) {
    return SetFilePointer(f,(LONG)p,NULL,FILE_BEGIN)==p;
}
/* Parse independently of the active stream. Ignore optional chunks, including
   the pad byte on odd lengths. Never count trailing tags as sample data. */
static U wav_scan(HANDLE f,WavInfo *w) {
    DWORD high=0;
    U h[3],end=GetFileSize(f,&high),fmt=0,fact=0;
    if(high || end>0x7fffffffu || end<12 || !wav_fetch(f,h,12) ||
       h[0]!=0x46464952 || h[2]!=0x45564157 || h[1]<4 || h[1]>end-8)return 0;
    end=h[1]+8;
    w->bytes=0;w->block_frames=0;
    for(U p=12,count=0;p<end && count<4096;count++){
        if(end-p<8 || !wav_seek(f,p) || !wav_fetch(f,h,8))return 0;
        p+=8;
        U n=h[1];
        if(n>end-p)return 0;
        if(h[0]==0x20746d66){ /* fmt */
            if(fmt || n<16 || n==17 || n>sizeof(w->fmt))return 0;
            w->fmt.f.cbSize=0;
            if(!wav_fetch(f,w->fmt.raw,n) ||
               (n>=18 && w->fmt.f.cbSize>n-18))return 0;
            fmt=n;
        }else if(h[0]==0x61746164){ /* data */
            if(!n || w->bytes)return 0;
            w->offset=p;w->bytes=n;
        }else if(h[0]==0x74636166 && n>=4){ /* fact */
            if(!wav_fetch(f,&fact,4))return 0;
        }
        p+=n+(n&1);
    }
    if(!w->bytes || !fmt)return 0;
    WAVEFORMATEX *s=&w->fmt.f;
    U c=s->nChannels,r=s->nSamplesPerSec,b=s->nBlockAlign,a=s->nAvgBytesPerSec;
    if((c!=1 && c!=2) || r<4000 || r>48000 || !b || b>WAV_INPUT)return 0;
    if(s->wFormatTag==WAVE_FORMAT_PCM){
        if((s->wBitsPerSample!=8 && s->wBitsPerSample!=16) ||
           b!=c*s->wBitsPerSample/8 || w->bytes%b)return 0;
        w->frames=w->bytes/b;
    }else{
        if(fmt<18 || !s->wFormatTag)return 0;
        if(s->wFormatTag==WAVE_FORMAT_IMA_ADPCM || s->wFormatTag==WAVE_FORMAT_ADPCM){
            int ima=s->wFormatTag==WAVE_FORMAT_IMA_ADPCM;
            if(s->cbSize<2 || s->wBitsPerSample!=4 || b<(ima?4:7)*c)return 0;
            if(ima && b%(4*c))return 0;
            if(!ima && (s->cbSize<4 || !w->fmt.raw[20] || w->fmt.raw[21] ||
                    s->cbSize<4u+4u*w->fmt.raw[20]))return 0;
            U n=w->fmt.raw[18]+256u*w->fmt.raw[19];
            if(n!=b*2/c-(ima?7:12) || w->bytes/b>0x7fffffffu/n)return 0;
            w->block_frames=n;
            w->frames=(w->bytes/b)*n;
            /* A shortened final IMA block can still have whole channel groups. */
            if(ima) {
                U last=w->bytes%b;
                if(last%(4*c))return 0;
                if(last)w->frames+=last*2/c-7;
            }
            /* Some encoders leave an incorrect nominal rate. Use the
               declared frame count per block for the ACM format. */
            s->nAvgBytesPerSec=(r*b)/n;
            if(fact && fact<w->frames)w->frames=fact;
        }else{
            if(!a || a>1000000)return 0;
            if(s->wFormatTag==WAVE_FORMAT_MPEGLAYER3 &&
               (s->cbSize<12 || !w->fmt.mp3.nFramesPerBlock || !w->fmt.mp3.nBlockSize))
                return 0;
            /* An ACM stream with no block timing needs a credible constant
               byte rate for random access. VBR seeking is not guaranteed. */
            int approx=MulDiv((int)w->bytes,(int)r,(int)a);
            if(approx<=0 || (fact && fact>(U)approx+2*r))return 0;
            w->frames=fact?fact:(U)approx;
        }
    }
    if(!w->frames || w->frames>0x7fffffffu)return 0;
    return (w->frames/r)*1000+(w->frames%r)*1000/r;
}
static U wav_length(const char *path) {
    WavInfo w;
    HANDLE f=CreateFileA(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                         FILE_ATTRIBUTE_NORMAL,NULL);
    if(f==INVALID_HANDLE_VALUE)return 0;
    U n=wav_scan(f,&w);
    CloseHandle(f);return n;
}

/* Load the Windows Audio Compression Manager for compressed WAV only.
   The block metadata above is for timing and seek offsets. The installed
   codec performs all decompression into interleaved signed PCM16. */
static int wav_acm_error(const char *stage,U result) {
    logtxt("Music: Windows ACM ");logtxt(stage);
    logtxt(" failed for WAVE tag ");number(wav_info.fmt.f.wFormatTag);
    if(result){logtxt(" (error ");number(result);logtxt(")");}
    logtxt(". Check the installed audio codec.\r\n");
    return 0;
}
#define WAV_ACM_FUNCS(X) X(Open) X(Size) X(PrepareHeader) X(Convert) X(UnprepareHeader) X(Close)
#define WAV_DECLARE(name) static __typeof__(&acmStream##name) wav_acm_##name;
WAV_ACM_FUNCS(WAV_DECLARE)
#undef WAV_DECLARE
static HMODULE wav_lib;
static HACMSTREAM wav_acm;
static ACMSTREAMHEADER wav_hdr;
static WAVEFORMATEX wav_out;
static U wav_input,wav_chunk,wav_start;
static int wav_prepared;
static int wav_acm_begin(WAVEFORMATEX *s) {
    wav_lib=LoadLibraryA("MSACM32.DLL");
    if(!wav_lib)return wav_acm_error("load",GetLastError());
#define WAV_LOAD(name) wav_acm_##name=(__typeof__(&acmStream##name))(uintptr_t) \
    GetProcAddress(wav_lib,"acmStream" #name); if(!wav_acm_##name)return wav_acm_error("lookup",GetLastError());
    WAV_ACM_FUNCS(WAV_LOAD)
#undef WAV_LOAD
#undef WAV_ACM_FUNCS
    wav_out.wFormatTag=WAVE_FORMAT_PCM;
    wav_out.nChannels=(WORD)wav_channels;
    wav_out.nSamplesPerSec=wav_rate;
    wav_out.nAvgBytesPerSec=wav_rate*2*wav_channels;
    wav_out.nBlockAlign=(WORD)(wav_channels*2);
    wav_out.wBitsPerSample=16;
    wav_out.cbSize=0;
    HACMSTREAM stream=NULL;
    MMRESULT rc=wav_acm_Open(&stream,NULL,s,&wav_out,NULL,0,0,0);
    if(rc)return wav_acm_error("stream open",rc);
    wav_acm=stream;
    U b=s->nBlockAlign;
    /* Keep each request within the codec's advertised output size.
       Halve the block count if a high compression ratio needs more room. */
    DWORD required=0;
    for(U units=WAV_INPUT/b;;units/=2){
        wav_chunk=units*b;
        rc=wav_acm_Size(stream,wav_chunk,&required,ACM_STREAMSIZEF_SOURCE);
        if(rc || !required)return wav_acm_error("stream sizing",rc);
        if(required<=WAV_OUTPUT)break;
        if(units==1)return wav_acm_error("block size",0);
    }
    wav_buffers=VirtualAlloc(NULL,sizeof(*wav_buffers),MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
    if(!wav_buffers){
        logtxt("Music: not enough memory for ACM buffers.\r\n");
        return 0;
    }
    wav_input=0;wav_start=ACM_STREAMCONVERTF_START;
    for(U i=0;i<sizeof(wav_hdr);i++)((Byte*)&wav_hdr)[i]=0;
    wav_hdr.cbStruct=sizeof(wav_hdr);
    wav_hdr.pbSrc=wav_buffers->input;wav_hdr.cbSrcLength=wav_chunk;
    wav_hdr.pbDst=(Byte*)wav_buffers->pcm;wav_hdr.cbDstLength=WAV_OUTPUT;
    rc=wav_acm_PrepareHeader(wav_acm,&wav_hdr,0);
    if(rc)return wav_acm_error("buffer setup",rc);
    wav_prepared=1;
    return 1;
}
static int wav_acm_more(void) {
    ACMSTREAMHEADER *h=&wav_hdr;
    Byte *wav_in=wav_buffers->input;
    for(U attempt=0;attempt<16;attempt++){
        U add=wav_chunk-wav_input;
        if(add>wav_bytes)add=wav_bytes;
        if(add && !wav_fetch(wav_file,wav_in+wav_input,add))return 0;
        wav_bytes-=add;wav_input+=add;
        if(!wav_input)return 0;
        h->cbSrcLength=wav_input;
        h->cbSrcLengthUsed=h->cbDstLengthUsed=0;
        U flags=wav_start | (wav_bytes?ACM_STREAMCONVERTF_BLOCKALIGN:ACM_STREAMCONVERTF_END);
        wav_start=0;
        MMRESULT rc=wav_acm_Convert(wav_acm,h,flags);
        if(rc || h->cbSrcLengthUsed>wav_input || h->cbDstLengthUsed>WAV_OUTPUT ||
           h->cbDstLengthUsed%(2*wav_channels))return wav_acm_error("conversion",rc);
        U used=h->cbSrcLengthUsed;
        if(!used && !h->cbDstLengthUsed)return wav_acm_error("conversion stalled",0);
        wav_input-=used;
        if(used)for(U i=0;i<wav_input;i++)wav_in[i]=wav_in[used+i];
        wav_ready=h->cbDstLengthUsed/(2*wav_channels);
        if(wav_ready)return 1;
    }
    return 0;
}

static void wav_end(void) {
    if(wav_prepared)wav_acm_UnprepareHeader(wav_acm,&wav_hdr,0);
    if(wav_acm)wav_acm_Close(wav_acm,0);
    if(wav_buffers){
        wav_hdr.pbSrc=wav_hdr.pbDst=NULL;
        VirtualFree(wav_buffers,0,MEM_RELEASE);
        wav_buffers=NULL;
    }
    if(wav_lib)FreeLibrary(wav_lib);
    if(wav_file && wav_file!=INVALID_HANDLE_VALUE)CloseHandle(wav_file);
    wav_file=NULL;wav_lib=NULL;wav_acm=NULL;wav_prepared=0;
    wav_frames=wav_ready=wav_skip=wav_cursor=0;
}
static int wav_begin(const char *path,U ms) {
    wav_end();
    wav_file=CreateFileA(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                         FILE_ATTRIBUTE_NORMAL,NULL);
    WavInfo *w=&wav_info;
    if(wav_file==INVALID_HANDLE_VALUE || ms>=wav_scan(wav_file,w))goto fail;
    WAVEFORMATEX *s=&w->fmt.f;
    U b=s->nBlockAlign,tag=s->wFormatTag,offset;
    wav_rate=s->nSamplesPerSec;wav_channels=s->nChannels;
    wav_bits=tag==WAVE_FORMAT_PCM?s->wBitsPerSample:16;
    U frame=(ms/1000)*wav_rate+(ms%1000)*wav_rate/1000;
    wav_frames=w->frames-frame;
    if(tag==WAVE_FORMAT_PCM)offset=frame*b;
    else{
        if(w->block_frames){
            offset=frame/w->block_frames*b;
            wav_skip=frame%w->block_frames;
        }else{
            /* Seek back half a second. Let a stateful codec rebuild its
               reservoir and discard the pre-roll before returning samples. */
            U before=ms>500?ms-500:0;
            offset=(U)MulDiv((int)before,(int)s->nAvgBytesPerSec,1000);
            if(offset>=w->bytes)goto fail;
            offset-=offset%b;
            U pos=(U)MulDiv((int)offset,(int)wav_rate,(int)s->nAvgBytesPerSec);
            if(pos>frame)goto fail;
            wav_skip=frame-pos;
            if(tag==WAVE_FORMAT_MPEGLAYER3)wav_skip+=w->fmt.mp3.nCodecDelay;
        }
        if(!wav_acm_begin(s))goto fail;
    }
    if(offset>=w->bytes || !wav_seek(wav_file,w->offset+offset))goto fail;
    wav_bytes=w->bytes-offset;
    return 1;
fail:
    wav_end();return 0;
}
static U wav_read(void *out,U bytes) {
    if(!wav_frames)return 0;
    U stride=wav_channels*(wav_bits/8),frames=bytes/stride;
    if(frames>wav_frames)frames=wav_frames;
    if(wav_info.fmt.f.wFormatTag==WAVE_FORMAT_PCM){
        if(!wav_fetch(wav_file,out,frames*stride)){wav_frames=0;return 0;}
        wav_frames-=frames;return frames*stride;
    }
    U done=0;
    while(done<frames){
        if(!wav_ready){
            if(!wav_acm_more()){wav_frames=0;break;}
            wav_cursor=0;
        }
        if(wav_skip){
            U n=wav_skip<wav_ready?wav_skip:wav_ready;
            wav_skip-=n;wav_ready-=n;wav_cursor+=n;
            continue;
        }
        U n=frames-done;
        if(n>wav_ready)n=wav_ready;
        Byte *dst=(Byte*)out+done*stride;
        const Byte *src=(Byte*)wav_buffers->pcm+wav_cursor*stride;
        U dwords=(n*stride)/4;
        __asm__ volatile("rep movsl" : "+D"(dst),"+S"(src),"+c"(dwords) : : "memory");
        if((n*stride)&2){dst[0]=src[0];dst[1]=src[1];}
        wav_ready-=n;wav_cursor+=n;
        wav_frames-=n;done+=n;
    }
    return done*stride;
}
