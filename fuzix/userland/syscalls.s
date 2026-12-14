        .public _exit
        .public open
        .public close
        .public read
        .public write
        .public fork
        .public execve
        .public waitpid
        .public pipe
        .public dup2
        .public sbrk
        .public umount

        .extern _Dp

        .section code, text

; void _exit(int status) -> call 0
_exit:
        tax
        lda     ##0
        .byte   0x00, 0x00
        rts

; int open(const char *path, int flags, int mode) -> call 1
open:
        tax
        ldy     dp:.tiny _Dp
        lda     dp:.tiny (_Dp+2)
        pha
        lda     ##1
        .byte   0x00, 0x00
        plx                             ; discard arg2 without clobbering A
        rts

; int close(int fd) -> call 2
close:
        tax
        lda     ##2
        .byte   0x00, 0x00
        rts

; int read(int fd, void *buf, int len) -> call 7
read:
        tax
        ldy     dp:.tiny _Dp
        lda     dp:.tiny (_Dp+2)
        pha
        lda     ##7
        .byte   0x00, 0x00
        plx
        rts

; int write(int fd, const void *buf, int len) -> call 8
write:
        tax
        ldy     dp:.tiny _Dp
        lda     dp:.tiny (_Dp+2)
        pha
        lda     ##8
        .byte   0x00, 0x00
        plx
        rts

; int execve(const char *path, char **argv, char **envp) -> call 23
execve:
        tax
        ldy     dp:.tiny _Dp
        lda     dp:.tiny (_Dp+2)
        pha
        lda     ##23
        .byte   0x00, 0x00
        plx
        rts

; void *sbrk(int incr) -> call 31
sbrk:
        tax
        lda     ##31
        .byte   0x00, 0x00
        rts

; int fork(void) -> call 32 (flags=0 in X)
fork:
        ldx     ##0
        lda     ##32
        .byte   0x00, 0x00
        rts

; int umount(const char *dev, int flags) -> call 34
umount:
        tax
        ldy     dp:.tiny _Dp
        lda     ##34
        .byte   0x00, 0x00
        rts

; int dup2(int oldfd, int newfd) -> call 36
dup2:
        tax
        ldy     dp:.tiny _Dp
        lda     ##36
        .byte   0x00, 0x00
        rts

; int pipe(int *fds) -> call 40
pipe:
        tax
        lda     ##40
        .byte   0x00, 0x00
        rts

; int waitpid(int pid, int *status, int options) -> call 55
waitpid:
        tax
        ldy     dp:.tiny _Dp
        lda     dp:.tiny (_Dp+2)
        pha
        lda     ##55
        .byte   0x00, 0x00
        plx
        rts
