#ifndef FUZIX_SYS_H
#define FUZIX_SYS_H

#define O_RDONLY 0
#define O_WRONLY 1
#define O_RDWR   2

void _exit(int status);
int open(const char *path, int flags, int mode);
int close(int fd);
int read(int fd, void *buf, int len);
int write(int fd, const void *buf, int len);
int fork(void);
int execve(const char *path, char **argv, char **envp);
int waitpid(int pid, int *status, int options);
int pipe(int *fds);
int dup2(int oldfd, int newfd);
void *sbrk(int incr);
int umount(const char *dev, int flags);

#endif
