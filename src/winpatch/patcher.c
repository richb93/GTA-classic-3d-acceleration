/* GTAPATCH. Freestanding Win32, i486 and later. Only original retail files
   are accepted. Each successful output is published by a no-replace rename. */
#define WIN32_LEAN_AND_MEAN
#define WINVER 0x0400
#define _WIN32_WINNT 0x0400
#include <windows.h>
#include <commdlg.h>
#define TITLE "GTA Windows Patcher"
#define COUNT 3

static DWORD word32(const BYTE *p) {
    DWORD value;
    __builtin_memcpy(&value,p,sizeof(value));
    return value;
}
#include "sha256.h"

typedef struct {
    DWORD input,output,size;
    const char *name;
    const BYTE *stream;
    BYTE before[32],after[32];
} Patch;
extern const BYTE delta97[],delta69[],delta61[];
static const Patch patches[COUNT]={
#include "meta.h"
};

/* The streams contain source spans, literal bytes, zero runs and overlapping
   back-references. All offsets and lengths are checked before each copy. */
static BOOL reconstruct(const Patch *p,const BYTE *src,BYTE *dst) {
    const BYTE *s=p->stream;
    DWORD n=p->size,out=0;
    while(n){
        if(n<4) return FALSE;
        DWORD header=word32(s), op=header>>30, size=header&0x3fffffff;
        n-=4; s+=4;
        if(!size || size>p->output-out) return FALSE;
        const BYTE *from;
        BOOL dwords=TRUE;
        if(op==0){
            if(size>n) return FALSE;
            from=s; s+=size; n-=size;
        }else if(op==3){
            /* The destination is fresh zero-filled VirtualAlloc memory. */
            out+=size;
            continue;
        }else{
            if(n<4) return FALSE;
            DWORD off=word32(s);
            n-=4; s+=4;
            if(op==1){
                if(off>p->input || size>p->input-off) return FALSE;
                from=src+off;
            }else{
                if(!off || off>out) return FALSE;
                from=dst+out-off;
                dwords=off>=4;
            }
        }
        BYTE *to=dst+out;
        /* Use 32-bit copies on the 486/Pentium. Short repeating patterns
           need byte copies so the next read sees the last write. */
        if(dwords && size>=4){
            DWORD count=size>>2;
            __asm__ volatile("cld; rep movsl" : "+S"(from),"+D"(to),"+c"(count) : : "memory");
            size&=3;
        }
        __asm__ volatile("cld; rep movsb" : "+S"(from),"+D"(to),"+c"(size) : : "memory");
        out=(DWORD)(to-dst);
    }
    return out==p->output;
}

static char inputs[COUNT][MAX_PATH], original[MAX_PATH], target[MAX_PATH], temp[MAX_PATH];
static char results[2400], picker[2048];
static unsigned used;
static BOOL quiet;
static unsigned length(const char *s){unsigned n=0; while(s[n]) n++; return n;}
static void note(const char *s) {
    while(*s && used+1<sizeof results) results[used++]=*s++;
    results[used]=0;
}
static BOOL eq(const char *s,const char *pattern) {
    while(*s && *pattern){
        char a=*s++;
        if(a>='A' && a<='Z') a+='a'-'A';
        if(a!=*pattern++) return FALSE;
    }
    return !*s && !*pattern;
}
static void copy(char *to,const char *s){while((*to++=*s++)){}}
static const char invalid[]="Use an unmodified retail Windows game EXE. This file does not match.";
static const char exists[]="Output already exists. Move it aside or choose another folder.";

static const char *make_file(const Patch *p,BYTE *buf) {
    BYTE *built=buf+p->input;
    if(!verified(buf,p->input,p->before)) return invalid;
    if(GetFileAttributesA(target)!=INVALID_FILE_ATTRIBUTES) return exists;
    if(!reconstruct(p,buf,built)) return "The patch data is damaged. Extract a fresh copy.";
    HANDLE file=CreateFileA(temp,GENERIC_READ|GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if(file==INVALID_HANDLE_VALUE)
        return "Cannot create the temporary file. Check for a matching .TMP or a read-only folder.";
    DWORD done=0;
    BOOL ok=WriteFile(file,built,p->output,&done,NULL) && done==p->output && FlushFileBuffers(file);
    const char *error="Could not finish writing the file. Check free disk space.";
    if(ok){
        error="The saved file failed verification. Check the disk and patcher.";
        ok=SetFilePointer(file,0,NULL,FILE_BEGIN)==0 &&
           ReadFile(file,built,p->output,&done,NULL) && done==p->output &&
           verified(built,p->output,p->after);
    }
    if(!CloseHandle(file)) ok=FALSE;
    if(ok){
        if(MoveFileA(temp,target)) return NULL;
        error="Could not rename the verified file. Check for an existing output.";
    }
    if(!DeleteFileA(temp)) return "Failed to finish. A temporary file may remain.";
    return error;
}

static const char *process(const char *name) {
    char *part=NULL;
    DWORD pathlen=GetFullPathNameA(name,MAX_PATH,original,&part);
    target[0]=0;
    if(!pathlen || pathlen>=MAX_PATH || !part || !*part)
        return "The file path is invalid or too long.";
    HANDLE source=CreateFileA(original,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                              FILE_ATTRIBUTE_NORMAL,NULL);
    if(source==INVALID_HANDLE_VALUE) return "Cannot open the original. Check the path and close the game.";
    DWORD high=0,bytes=GetFileSize(source,&high);
    const Patch *p=NULL;
    for(unsigned i=0;i<COUNT;i++)
        if(!high && bytes==patches[i].input) p=&patches[i];
    if(!p){CloseHandle(source); return invalid;}
    unsigned base=(unsigned)(part-original),stem=length(p->name);
    if(base+stem+4>=MAX_PATH){CloseHandle(source); return "Output path too long.";}
    for(unsigned i=0;i<base;i++) target[i]=original[i];
    copy(target+base,p->name);
    copy(target+base+stem,".EXE");
    copy(temp,target);
    copy(temp+base+stem,".TMP");
    BYTE *data=VirtualAlloc(NULL,p->input+p->output,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!data){CloseHandle(source); return "Not enough memory. Close other programs and try again.";}
    DWORD got=0;
    BOOL ok=ReadFile(source,data,bytes,&got,NULL) && got==bytes;
    if(!CloseHandle(source)) ok=FALSE;
    const char *error=ok ? make_file(p,data) : "Cannot read the original file.";
    VirtualFree(data,0,MEM_RELEASE);
    return error;
}

static const char help[]=
    "Select one to three original Windows EXEs, or drop them on GTAPATCH.EXE.\r\n"
    "New files go beside the originals. Existing files are kept.\r\n\r\n"
    "GTAPATCH [/quiet] \"GRAND THEFT AUTO.EXE\" GTA_UK.EXE GTA_61.EXE";

/* Windows paths cannot contain a double quote. Quotes on the command line
   group spaces and tabs. A switch is accepted only before the first path. */
static int next(const char **cursor,char *dest) {
    const char *p=*cursor;
    while(*p==' ' || *p=='\t') p++;
    if(!*p) return 0;
    unsigned n=0;
    BOOL quoted=FALSE;
    while(*p && (quoted || (*p!=' ' && *p!='\t'))){
        if(*p=='"') quoted=!quoted;
        else{
            if(n==MAX_PATH-1) return -1;
            dest[n++]=*p;
        }
        p++;
    }
    dest[n]=0; *cursor=p;
    return (quoted || !n) ? -1:1;
}

static void finish(unsigned code,const char *text){
    if(!quiet && text) MessageBoxA(NULL,text,TITLE,MB_OK|(code ? MB_ICONEXCLAMATION:MB_ICONINFORMATION));
    ExitProcess(code);
}

static unsigned choose(void) {
    static OPENFILENAMEA dialog;
    /* Version 4 OPENFILENAMEA is 76 bytes, including the template name. */
    dialog.lStructSize=76;
    dialog.lpstrFile=picker;
    dialog.nMaxFile=sizeof(picker);
    dialog.lpstrTitle="GTA Patcher - Select original Windows game EXEs";
    dialog.lpstrFilter="Windows executables (*.exe)\0*.exe\0All files (*.*)\0*.*\0";
    dialog.Flags=OFN_EXPLORER|OFN_ALLOWMULTISELECT|OFN_FILEMUSTEXIST|OFN_PATHMUSTEXIST|
                 OFN_HIDEREADONLY|OFN_NOCHANGEDIR;
    if(!GetOpenFileNameA(&dialog))
        finish(2,CommDlgExtendedError() ? "Could not open that selection. Choose up to three EXEs." : NULL);
    unsigned dir=length(picker);
    if(dialog.nFileOffset<=dir){
        if(!dir || dir>=MAX_PATH) finish(2,"File path too long.");
        copy(inputs[0],picker);
        return 1;
    }
    /* Multiple selections return a directory then NUL-separated leaf names. */
    unsigned count=0;
    for(const char *name=picker+dir+1;*name;name+=length(name)+1){
        if(count==COUNT) finish(2,help);
        unsigned slash=dir && picker[dir-1]!='\\';
        if(dir+slash+length(name)>=MAX_PATH) finish(2,"File path too long.");
        char *path=inputs[count++];
        copy(path,picker);
        if(slash) path[dir]='\\';
        copy(path+dir+slash,name);
    }
    return count;
}

void WINAPI start(void) {
    const char *line=GetCommandLineA();
    char arg[MAX_PATH];
    if(next(&line,arg)!=1) finish(2,help);
    int status;
    unsigned count=0;
    while((status=next(&line,arg))>0){
        if(!count && !quiet && eq(arg,"/quiet")){quiet=TRUE;continue;}
        if(!count && (eq(arg,"/?") || eq(arg,"--help"))) finish(0,help);
        if(count>=COUNT) finish(2,help);
        copy(inputs[count++],arg);
    }
    if(status<0 || (quiet && !count)) finish(2,help);
    if(!count) count=choose();
    if(!count) finish(2,help);
    unsigned failed=0;
    for(unsigned i=0;i<count;i++){
        const char *error=process(inputs[i]);
        if(i) note("\r\n\r\n");
        if(error){
            failed++;
            note(inputs[i]);note("\r\n");note(error);
            if(error==exists){note("\r\n");note(target);}
        }else{
            note("Created and verified\r\n");note(target);
        }
    }
    finish(failed ? 1:0,results);
}
