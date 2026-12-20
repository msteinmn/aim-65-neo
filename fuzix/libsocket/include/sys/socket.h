#ifndef _NEO_SYS_SOCKET_H
#define _NEO_SYS_SOCKET_H

#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>

typedef uint16_t sa_family_t;
typedef uint16_t socklen_t;

#define AF_INET      2
#define PF_INET      AF_INET
#define SOCK_STREAM  1
#define SOCK_DGRAM   2
#define IPPROTO_IP   0
#define IPPROTO_TCP  6
#define IPPROTO_UDP  17

#define SOL_SOCKET   1
#define SO_REUSEADDR 2

struct sockaddr {
    sa_family_t sa_family;
    char        sa_data[14];
};

extern int socket(int domain, int type, int protocol);
extern int connect(int fd, const struct sockaddr *addr, socklen_t addrlen);
extern int bind(int fd, const struct sockaddr *addr, socklen_t addrlen);
extern int listen(int fd, int backlog);
extern int accept(int fd, struct sockaddr *addr, socklen_t *addrlen);
extern ssize_t send(int fd, const void *buf, size_t len, int flags);
extern ssize_t recv(int fd, void *buf, size_t len, int flags);
extern ssize_t sendto(int fd, const void *buf, size_t len, int flags,
                      const struct sockaddr *dest, socklen_t addrlen);
extern ssize_t recvfrom(int fd, void *buf, size_t len, int flags,
                        struct sockaddr *src, socklen_t *addrlen);
extern int setsockopt(int fd, int level, int optname, const void *optval, socklen_t optlen);

#endif
