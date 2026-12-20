#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <neo_tls.h>

#define SOCK_IOC_BASE       0x1300U
#define SOCK_IOC_OPEN       (SOCK_IOC_BASE | 0x01U)
#define SOCK_IOC_CONNECT    (SOCK_IOC_BASE | 0x02U)
#define SOCK_IOC_TLS_CONN   (SOCK_IOC_BASE | 0x03U)
#define SOCK_IOC_BIND       (SOCK_IOC_BASE | 0x04U)
#define SOCK_IOC_LISTEN     (SOCK_IOC_BASE | 0x05U)
#define SOCK_IOC_ACCEPT     (SOCK_IOC_BASE | 0x06U)
#define SOCK_IOC_SENDTO     (SOCK_IOC_BASE | 0x07U)
#define SOCK_IOC_RESOLVE    (SOCK_IOC_BASE | 0x09U)

static int8_t fd_to_slot[16];
static uint8_t fd_map_init;

static void ensure_map(void)
{
    int i;
    if (fd_map_init)
        return;
    for (i = 0; i < 16; i++)
        fd_to_slot[i] = -1;
    fd_map_init = 1;
}

static int open_free_slot(int *slot_out)
{
    char path[16];
    int i, fd;
    ensure_map();
    for (i = 0; i < 4; i++) {
        strcpy(path, "/dev/sock0");
        path[9] = (char)('0' + i);
        fd = open(path, O_RDWR);
        if (fd >= 0) {
            if (fd < 16)
                fd_to_slot[fd] = (int8_t)i;
            if (slot_out)
                *slot_out = i;
            return fd;
        }
    }
    errno = EMFILE;
    return -1;
}

int socket(int domain, int type, int protocol)
{
    int fd, slot;
    uint8_t args[2];
    if (domain != AF_INET) {
        errno = EAFNOSUPPORT;
        return -1;
    }
    fd = open_free_slot(&slot);
    if (fd < 0)
        return -1;
    args[0] = (type == SOCK_DGRAM) ? 2U : 1U;
    args[1] = (uint8_t)protocol;
    if (ioctl(fd, SOCK_IOC_OPEN, args) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static void pack_sin(uint8_t *dst, const struct sockaddr *addr)
{
    const struct sockaddr_in *sin = (const struct sockaddr_in *)addr;
    memcpy(dst, &sin->sin_addr.s_addr, 4);
    memcpy(dst + 4, &sin->sin_port, 2);
}

int connect(int fd, const struct sockaddr *addr, socklen_t addrlen)
{
    uint8_t buf[6];
    if (!addr || addrlen < sizeof(struct sockaddr_in)) {
        errno = EINVAL;
        return -1;
    }
    pack_sin(buf, addr);
    return ioctl(fd, SOCK_IOC_CONNECT, buf);
}

int neo_tls_connect(int fd, uint32_t ip_net, uint16_t port_net, const char *sni)
{
    uint8_t buf[60];
    size_t n = sni ? strlen(sni) : 0;
    if (n > 53)
        n = 53;
    memcpy(buf, &ip_net, 4);
    memcpy(buf + 4, &port_net, 2);
    buf[6] = (uint8_t)n;
    if (n)
        memcpy(buf + 7, sni, n);
    return ioctl(fd, SOCK_IOC_TLS_CONN, buf);
}

int bind(int fd, const struct sockaddr *addr, socklen_t addrlen)
{
    uint8_t buf[6];
    if (!addr || addrlen < sizeof(struct sockaddr_in)) {
        errno = EINVAL;
        return -1;
    }
    pack_sin(buf, addr);
    return ioctl(fd, SOCK_IOC_BIND, buf);
}

int listen(int fd, int backlog)
{
    uint8_t b = (backlog > 0 && backlog < 255) ? (uint8_t)backlog : 4U;
    return ioctl(fd, SOCK_IOC_LISTEN, &b);
}

int accept(int fd, struct sockaddr *addr, socklen_t *addrlen)
{
    int child_fd, child_slot;
    uint8_t buf[16];
    child_fd = open_free_slot(&child_slot);
    if (child_fd < 0)
        return -1;
    buf[0] = (uint8_t)child_slot;
    if (ioctl(fd, SOCK_IOC_ACCEPT, buf) < 0) {
        close(child_fd);
        return -1;
    }
    if (addr && addrlen && *addrlen >= sizeof(struct sockaddr_in)) {
        struct sockaddr_in *sin = (struct sockaddr_in *)addr;
        memset(sin, 0, sizeof(*sin));
        sin->sin_family = AF_INET;
        memcpy(&sin->sin_addr.s_addr, buf, 4);
        memcpy(&sin->sin_port, buf + 4, 2);
        *addrlen = sizeof(struct sockaddr_in);
    }
    return child_fd;
}

ssize_t send(int fd, const void *buf, size_t len, int flags)
{
    (void)flags;
    return write(fd, buf, len);
}

ssize_t recv(int fd, void *buf, size_t len, int flags)
{
    (void)flags;
    return read(fd, buf, len);
}

ssize_t sendto(int fd, const void *buf, size_t len, int flags,
               const struct sockaddr *dest, socklen_t addrlen)
{
    uint8_t pkt[60];
    size_t dlen = len;
    (void)flags;
    if (!dest || addrlen < sizeof(struct sockaddr_in)) {
        errno = EINVAL;
        return -1;
    }
    if (dlen > 53)
        dlen = 53;
    pack_sin(pkt, dest);
    pkt[6] = (uint8_t)dlen;
    if (dlen)
        memcpy(pkt + 7, buf, dlen);
    return (ssize_t)ioctl(fd, SOCK_IOC_SENDTO, pkt);
}

ssize_t recvfrom(int fd, void *buf, size_t len, int flags,
                 struct sockaddr *src, socklen_t *addrlen)
{
    uint8_t tmp[60];
    ssize_t r;
    size_t pay;
    (void)flags;
    r = read(fd, tmp, sizeof(tmp));
    if (r < 6)
        return (r < 0) ? -1 : 0;
    if (src && addrlen && *addrlen >= sizeof(struct sockaddr_in)) {
        struct sockaddr_in *sin = (struct sockaddr_in *)src;
        memset(sin, 0, sizeof(*sin));
        sin->sin_family = AF_INET;
        memcpy(&sin->sin_addr.s_addr, tmp, 4);
        memcpy(&sin->sin_port, tmp + 4, 2);
        *addrlen = sizeof(struct sockaddr_in);
    }
    pay = (size_t)(r - 6);
    if (pay > len)
        pay = len;
    if (pay)
        memcpy(buf, tmp + 6, pay);
    return (ssize_t)pay;
}

int setsockopt(int fd, int level, int optname, const void *optval, socklen_t optlen)
{
    (void)fd; (void)level; (void)optname; (void)optval; (void)optlen;
    return 0;
}

int inet_aton(const char *cp, struct in_addr *inp)
{
    uint8_t b[4];
    int part = 0;
    unsigned int val = 0;
    int digits = 0;
    if (!cp)
        return 0;
    while (*cp) {
        if (*cp >= '0' && *cp <= '9') {
            val = val * 10U + (unsigned int)(*cp - '0');
            if (val > 255U)
                return 0;
            digits = 1;
        } else if (*cp == '.') {
            if (!digits || part >= 3)
                return 0;
            b[part++] = (uint8_t)val;
            val = 0;
            digits = 0;
        } else {
            return 0;
        }
        cp++;
    }
    if (!digits || part != 3)
        return 0;
    b[3] = (uint8_t)val;
    if (inp)
        memcpy(&inp->s_addr, b, 4);
    return 1;
}

in_addr_t inet_addr(const char *cp)
{
    struct in_addr a;
    if (!inet_aton(cp, &a))
        return INADDR_NONE;
    return a.s_addr;
}

char *inet_ntoa(struct in_addr in)
{
    static char s[16];
    const uint8_t *b = (const uint8_t *)&in.s_addr;
    sprintf(s, "%u.%u.%u.%u", b[0], b[1], b[2], b[3]);
    return s;
}

int neo_resolve(const char *host, uint32_t *ip_net_out)
{
    struct in_addr a;
    int fd;
    uint8_t buf[60];
    size_t n;
    if (!host || !ip_net_out) {
        errno = EINVAL;
        return -1;
    }
    if (inet_aton(host, &a)) {
        *ip_net_out = a.s_addr;
        return 0;
    }
    fd = open_free_slot(NULL);
    if (fd < 0)
        return -1;
    n = strlen(host);
    if (n > 58)
        n = 58;
    memcpy(buf, host, n);
    buf[n] = 0;
    if (ioctl(fd, SOCK_IOC_RESOLVE, buf) < 0) {
        close(fd);
        return -1;
    }
    close(fd);
    memcpy(ip_net_out, buf, 4);
    return 0;
}

struct hostent *gethostbyname(const char *name)
{
    static struct hostent he;
    static uint32_t ip_buf;
    static char *addr_list[2];
    static char *alias_list[1];
    static char name_buf[60];
    if (neo_resolve(name, &ip_buf) < 0)
        return NULL;
    strncpy(name_buf, name, sizeof(name_buf) - 1);
    name_buf[sizeof(name_buf) - 1] = 0;
    addr_list[0] = (char *)&ip_buf;
    addr_list[1] = NULL;
    alias_list[0] = NULL;
    he.h_name = name_buf;
    he.h_aliases = alias_list;
    he.h_addrtype = AF_INET;
    he.h_length = 4;
    he.h_addr_list = addr_list;
    return &he;
}

uint16_t ntohs(uint16_t v)
{
    return htons(v);
}

uint32_t ntohl(uint32_t v)
{
    return htonl(v);
}
