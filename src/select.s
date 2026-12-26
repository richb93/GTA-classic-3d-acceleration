# Win32 x86. Runs before the original CRT startup, outside DllMain.
# Offsets are relative to .fxdata. See launch.py for the layout.
.text
.code32
.intel_syntax noprefix
.macro addr off
    lea eax,[ebx+\off]
    push eax
.endm
.macro api off
    mov eax,[ebx+\off]
    call dword ptr [ebp+eax]
.endm
.macro resolve off,slot
    addr \off
    push esi
    api 0x610
    test eax,eax
    jz initerr
    mov [ebx+\slot],eax
.endm
.macro compare off,target
    addr \off
    addr 0x920
    call dword ptr [ebx+0x908]
    test eax,eax
    jz \target
.endm

start:
    pushfd
    pushad
    call getpc
getpc:
    pop ebx
    add ebx,0xdf9
    cld
    mov ebp,ebx
    sub ebp,[ebx+0x600]
    addr 0x660
    api 0x608
    test eax,eax
    jz initerr
    mov esi,eax
    resolve 0x700,0x900
    resolve 0x720,0x904
    resolve 0x740,0x908
    resolve 0x750,0x90c
    resolve 0x770,0x910
    push 260
    addr 0x940
    push 0
    api 0x60c
    cmp eax,5
    jb initerr
    cmp eax,260
    jae initerr
    lea ecx,[ebx+0x940]
    # The installed game can be renamed. Keep the absolute directory and
    # filename stem returned by Windows, replacing the .EXE extension.
    lea edi,[ecx+eax-4]
    cmp byte ptr [edi],46
    jne initerr
    mov dword ptr [edi],0x494e492e
    mov byte ptr [edi+4],0
    addr 0x940
    call dword ptr [ebx+0x90c]
    cmp eax,-1
    jne logging
    # The new file does not exist. Copy M14 settings without replacing
    # any file another instance might have just created.
    lea ecx,[ebx+0x940]
scan:
    cmp edi,ecx
    jbe initerr
    cmp byte ptr [edi-1],92
    je folder
    cmp byte ptr [edi-1],47
    je folder
    dec edi
    jmp scan
folder:
    sub edi,ecx
    cmp edi,248
    ja logging
    mov esi,ecx
    mov ecx,edi
    sub esp,260
    mov edi,esp
    rep movsb
    lea esi,[ebx+0x620]
    mov ecx,12
    rep movsb
    mov edi,esp
    push 1
    addr 0x940
    push edi
    call dword ptr [ebx+0x910]
    add esp,260
logging:
    # Keep the flag immediately after the shared MAX_PATH INI buffer.
    mov dword ptr [ebx+0xa44],0
    addr 0x940
    push 32
    addr 0x920
    addr 0x6f0
    addr 0x7e0
    addr 0x7d0
    call dword ptr [ebx+0x900]
    test eax,eax
    jnz log_value
    addr 0x940
    addr 0x7f0
    addr 0x7e0
    addr 0x7d0
    call dword ptr [ebx+0x904]
    jmp renderer
log_value:
    cmp eax,1
    jne renderer
    cmp byte ptr [ebx+0x920],49
    sete byte ptr [ebx+0xa44]
renderer:
    addr 0x940
    push 32
    addr 0x920
    addr 0x6f0
    addr 0x680
    addr 0x670
    call dword ptr [ebx+0x900]
    test eax,eax
    jz automatic
choose:
    compare 0x690,directdraw
    compare 0x6a0,glide
    compare 0x6b0,direct3d
    compare 0x6c0,direct3d
    compare 0x6d0,glide
    compare 0x6e0,directdraw
    lea esi,[ebx+0x780]
    jmp fail
automatic:
    xor eax,eax
    jmp select
glide:
    mov eax,1
    jmp select
direct3d:
    mov eax,2
    jmp select
directdraw:
    mov eax,4
select:
    # Hardware probing waits until the main game thread creates its window.
    mov [ebx+0xa48],eax
    mov edx,[ebx+0x630]
    add edx,ebp
    push edx
    # Resolve the additional Windows imports to the common API slots.
    addr 0x660
    api 0x608
    lea edi,[ebx+0xb00]
    call resolve_api
    addr 0x640
    api 0x608
    lea edi,[ebx+0xb80]
    call resolve_api
    pop edx
    # All renderers share the same game hooks, menu and audio state.
    mov esi,[edx]
    add esi,ebp
    mov edi,[ebx+0x63c]
    add edi,ebp
    mov ecx,[edx+4]
    rep movsd
    mov eax,[edx+8]
    add eax,ebp
    lea esi,[edx+16]
    lea edi,[ebx+0x940]
    push edi
    push 1
    push ebp
    call eax
    test eax,eax
    jz initerr
    lea edi,[ebx+0x408]
bind:
    lodsd
    test eax,eax
    jz ready
    add eax,ebp
    stosd
    jmp bind
resolve_api:
    test eax,eax
    jz loaderr
    mov esi,eax
next_api:
    mov eax,[edi]
    test eax,eax
    jz done
    add eax,ebp
    push eax
    push esi
    api 0x610
    test eax,eax
    jz loaderr
    stosd
    jmp next_api
done:
    ret
initerr:
    lea esi,[ebx+0x800]
    jmp fail
loaderr:
    lea esi,[ebx+0x880]
fail:
    push 0x10
    addr 0x940
    push esi
    push 0
    api 0x61c
    push 1
    api 0x618
    int3
ready:
    popad
    popfd
    .byte 0xe9
    .long 0
