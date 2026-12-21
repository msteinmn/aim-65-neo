#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>

#if defined(__CALYPSI__) || defined(__FUZIX__)
#include <neo_tls.h>
#else
#include <arpa/inet.h>
#include <netdb.h>
#endif

#include "ubasic.h"
#include "stream.h"

#define STRM_FLAG_OPEN    0x01
#define STRM_FLAG_READ    0x02
#define STRM_FLAG_WRITE   0x04
#define STRM_FLAG_SOCK    0x08
#define STRM_FLAG_EOF     0x10
#define STRM_FLAG_UDP     0x20

struct stream_chan {
  int fd;
  uint8_t flags;
  uint8_t rpos;
  uint8_t rlen;
  uint8_t wlen;
  struct sockaddr_in peer;
  char rbuf[128];
  char wbuf[64];
};

static struct stream_chan chans[STREAM_MAX_CHANNELS];

static struct stream_chan *get_chan(int ch)
{
  if (ch < 1 || ch > STREAM_MAX_CHANNELS)
    return NULL;
  return &chans[ch - 1];
}

void stream_init(void)
{
  int i;
  for (i = 0; i < STREAM_MAX_CHANNELS; i++) {
    chans[i].fd = -1;
    chans[i].flags = 0;
    chans[i].rpos = 0;
    chans[i].rlen = 0;
    chans[i].wlen = 0;
  }
}

int stream_flush(int ch)
{
  struct stream_chan *sc = get_chan(ch);
  size_t off = 0;

  if (!sc || !(sc->flags & STRM_FLAG_OPEN))
    return -1;
  while (off < sc->wlen) {
    if (sc->flags & STRM_FLAG_UDP) {
      size_t chunk = sc->wlen - off;
      ssize_t w;
      if (chunk > 53u)
        chunk = 53u;
      w = sendto(sc->fd, sc->wbuf + off, chunk, 0,
                 (struct sockaddr *)&sc->peer, sizeof(sc->peer));
      if (w < 0) {
        if (errno == EINTR)
          continue;
        sc->wlen = 0;
        return -1;
      }
      off += chunk;
    } else {
      ssize_t w = write(sc->fd, sc->wbuf + off, sc->wlen - off);
      if (w < 0) {
        if (errno == EINTR)
          continue;
        sc->wlen = 0;
        return -1;
      }
      if (w == 0) {
        sc->wlen = 0;
        return -1;
      }
      off += (size_t)w;
    }
  }
  sc->wlen = 0;
  return 0;
}

int stream_close(int ch)
{
  struct stream_chan *sc = get_chan(ch);
  int fd;

  if (!sc)
    return -1;
  if (!(sc->flags & STRM_FLAG_OPEN))
    return 0;

  if (sc->wlen > 0)
    stream_flush(ch);
  fd = sc->fd;
  sc->fd = -1;
  sc->flags = 0;
  sc->rpos = 0;
  sc->rlen = 0;
  sc->wlen = 0;
  if (fd >= 0)
    close(fd);
  return 0;
}

void stream_close_all(void)
{
  int ch;
  for (ch = 1; ch <= STREAM_MAX_CHANNELS; ch++) {
    if (chans[ch - 1].flags & STRM_FLAG_OPEN)
      stream_close(ch);
  }
}

int stream_is_open(int ch)
{
  struct stream_chan *sc = get_chan(ch);
  return (sc && (sc->flags & STRM_FLAG_OPEN)) ? 1 : 0;
}

static int parse_host_port(const char *spec, char *host, size_t host_sz, uint16_t *port_out)
{
  const char *colon = strrchr(spec, ':');
  size_t hlen;
  unsigned long p;
  const char *q;

  if (!colon || colon == spec || colon[1] == '\0')
    return -1;
  hlen = (size_t)(colon - spec);
  if (hlen >= host_sz)
    hlen = host_sz - 1;
  memcpy(host, spec, hlen);
  host[hlen] = '\0';

  p = 0;
  for (q = colon + 1; *q; q++) {
    if (!isdigit((unsigned char)*q))
      return -1;
    p = p * 10ul + (unsigned long)(*q - '0');
    if (p > 65535ul)
      return -1;
  }
  if (p == 0)
    return -1;
  *port_out = (uint16_t)p;
  return 0;
}

static int resolve_ipv4(const char *host, uint32_t *ip_out)
{
#if defined(__CALYPSI__) || defined(__FUZIX__)
  return neo_resolve(host, ip_out);
#else
  struct in_addr ina;
  struct addrinfo hints, *res = NULL;
  if (inet_pton(AF_INET, host, &ina) == 1) {
    *ip_out = ina.s_addr;
    return 0;
  }
  memset(&hints, 0, sizeof(hints));
  hints.ai_family = AF_INET;
  if (getaddrinfo(host, NULL, &hints, &res) != 0 || !res)
    return -1;
  *ip_out = ((struct sockaddr_in *)res->ai_addr)->sin_addr.s_addr;
  freeaddrinfo(res);
  return 0;
#endif
}

static int open_socket_uri(const char *target, struct sockaddr_in *peer_out, int *is_udp_out)
{
  char host[64];
  uint16_t port = 0;
  uint32_t ip = 0;
  int sfd, is_tls = 0, is_udp = 0;
  const char *spec;
  struct sockaddr_in sin;

  *is_udp_out = 0;
  if (strncasecmp(target, "tcp://", 6) == 0) {
    spec = target + 6;
  } else if (strncasecmp(target, "tls://", 6) == 0) {
    spec = target + 6;
    is_tls = 1;
  } else if (strncasecmp(target, "udp://", 6) == 0) {
    spec = target + 6;
    is_udp = 1;
  } else {
    return -2;
  }

  if (parse_host_port(spec, host, sizeof(host), &port) < 0)
    return -2;
  if (resolve_ipv4(host, &ip) < 0)
    return -2;

  sfd = socket(AF_INET, is_udp ? SOCK_DGRAM : SOCK_STREAM, 0);
  if (sfd < 0)
    return -2;

  if (is_tls) {
#if defined(__CALYPSI__) || defined(__FUZIX__)
    if (neo_tls_connect(sfd, ip, htons(port), host) < 0) {
      close(sfd);
      return -2;
    }
    return sfd;
#else
    close(sfd);
    return -2;
#endif
  }

  memset(&sin, 0, sizeof(sin));
  sin.sin_family = AF_INET;
  sin.sin_addr.s_addr = ip;
  sin.sin_port = htons(port);
  if (is_udp) {
    *peer_out = sin;
    *is_udp_out = 1;
    return sfd;
  }
  if (connect(sfd, (struct sockaddr *)&sin, sizeof(sin)) < 0) {
    close(sfd);
    return -2;
  }
  return sfd;
}

int stream_open(int ch, const char *target, const char *mode)
{
  struct stream_chan *sc = get_chan(ch);
  int fd, oflags = O_RDONLY;
  uint8_t sflags = STRM_FLAG_OPEN;
  int is_net;

  if (!sc || !target || !*target)
    return -1;
  if (sc->flags & STRM_FLAG_OPEN)
    stream_close(ch);

  is_net = (strncasecmp(target, "tcp://", 6) == 0 ||
            strncasecmp(target, "tls://", 6) == 0 ||
            strncasecmp(target, "udp://", 6) == 0);

  if (is_net) {
    int is_udp = 0;
    fd = open_socket_uri(target, &sc->peer, &is_udp);
    if (fd < 0)
      return -2;
    sflags |= STRM_FLAG_READ | STRM_FLAG_WRITE | STRM_FLAG_SOCK;
    if (is_udp)
      sflags |= STRM_FLAG_UDP;
  } else {
    char m0 = (mode && mode[0]) ? (char)tolower((unsigned char)mode[0]) : 'r';
    char m1 = (mode && mode[0]) ? (char)tolower((unsigned char)mode[1]) : '\0';
    if (m0 == 'r' && (m1 == '+' || m1 == 'w')) {
      oflags = O_RDWR | O_CREAT;
      sflags |= STRM_FLAG_READ | STRM_FLAG_WRITE;
    } else if (m0 == 'r' || m0 == 'i') {
      oflags = O_RDONLY;
      sflags |= STRM_FLAG_READ;
    } else if (m0 == 'w' || m0 == 'o') {
      oflags = O_WRONLY | O_CREAT | O_TRUNC;
      sflags |= STRM_FLAG_WRITE;
    } else if (m0 == 'a') {
      oflags = O_WRONLY | O_CREAT | O_APPEND;
      sflags |= STRM_FLAG_WRITE;
    } else {
      return -1;
    }
    fd = open(target, oflags, 0644);
    if (fd < 0)
      return -2;
  }

  sc->fd = fd;
  sc->flags = sflags;
  sc->rpos = 0;
  sc->rlen = 0;
  sc->wlen = 0;
  return 0;
}

int stream_putc(int ch, char c)
{
  struct stream_chan *sc = get_chan(ch);
  if (!sc || !(sc->flags & STRM_FLAG_OPEN) || !(sc->flags & STRM_FLAG_WRITE))
    return -1;
  sc->wbuf[sc->wlen++] = c;
  if (sc->wlen >= sizeof(sc->wbuf))
    return stream_flush(ch);
  return 0;
}

/* Returns byte (0..255), -1 on EOF, -2 on EINTR/BREAK, -3 on error. */
static int stream_getc(struct stream_chan *sc)
{
  ssize_t n;

  if (!(sc->flags & STRM_FLAG_OPEN) || !(sc->flags & STRM_FLAG_READ))
    return -3;
  if (sc->rpos < sc->rlen)
    return (unsigned char)sc->rbuf[sc->rpos++];
  if (sc->flags & STRM_FLAG_EOF)
    return -1;
  if (ubasic_brk_flag)
    return -2;

  if (sc->flags & STRM_FLAG_UDP) {
    struct sockaddr_in src_addr;
    socklen_t slen = sizeof(src_addr);
    n = recvfrom(sc->fd, sc->rbuf, sizeof(sc->rbuf), 0,
                 (struct sockaddr *)&src_addr, &slen);
  } else {
    n = read(sc->fd, sc->rbuf, sizeof(sc->rbuf));
  }
  if (n < 0) {
    if (errno == EINTR || ubasic_brk_flag)
      return -2;
    sc->flags |= STRM_FLAG_EOF;
    return -3;
  }
  if (n == 0) {
    sc->flags |= STRM_FLAG_EOF;
    return -1;
  }
  sc->rpos = 0;
  sc->rlen = (uint8_t)n;
  return (unsigned char)sc->rbuf[sc->rpos++];
}

int stream_read_line(int ch, char *buf, size_t cap)
{
  struct stream_chan *sc = get_chan(ch);
  size_t len = 0;
  int got_any = 0;

  if (!sc || !(sc->flags & STRM_FLAG_OPEN) || !(sc->flags & STRM_FLAG_READ) || cap == 0)
    return -3;

  {
    int was_eof = (sc->flags & STRM_FLAG_EOF) != 0;
    for (;;) {
      int c = stream_getc(sc);
      if (c == -2) {
        buf[len] = '\0';
        return -2;
      }
      if (c < 0) {
        buf[len] = '\0';
        if (got_any)
          return (int)len;
        /* Socket EOF cannot peek-block without deadlocking interactive peers.
         * Return "" once on clean peer-close so EOF(ch) terminates the loop;
         * raise EOF error if already at EOF. */
        if (c == -1 && !was_eof && (sc->flags & STRM_FLAG_SOCK))
          return 0;
        return c;
      }
      got_any = 1;
      if (c == '\n')
        break;
      if (c == '\r')
        continue;
      if (len + 1 < cap)
        buf[len++] = (char)c;
    }
  }
  buf[len] = '\0';
  return (int)len;
}

int stream_read_field(int ch, char *buf, size_t cap, int *was_quoted)
{
  struct stream_chan *sc = get_chan(ch);
  size_t len = 0;
  int c;

  if (!sc || !(sc->flags & STRM_FLAG_OPEN) || !(sc->flags & STRM_FLAG_READ) || cap == 0)
    return -3;
  if (was_quoted)
    *was_quoted = 0;

  /* Skip leading whitespace/empty newlines */
  do {
    c = stream_getc(sc);
    if (c < 0) {
      buf[0] = '\0';
      return c;
    }
  } while (c == ' ' || c == '\t' || c == '\r' || c == '\n');

  if (c == '"') {
    if (was_quoted)
      *was_quoted = 1;
    for (;;) {
      c = stream_getc(sc);
      if (c == -2) {
        buf[len] = '\0';
        return -2;
      }
      if (c < 0 || c == '"' || c == '\n')
        break;
      if (c == '\r')
        continue;
      if (len + 1 < cap)
        buf[len++] = (char)c;
    }
    if (c == '"') {
      /* Consume trailing delimiter up to comma or newline */
      do {
        c = stream_getc(sc);
      } while (c == ' ' || c == '\t' || c == '\r');
      if (c >= 0 && c != ',' && c != '\n') {
        if (sc->rpos > 0)
          sc->rpos--;
      }
    }
  } else {
    while (c >= 0 && c != ',' && c != '\n') {
      if (c != '\r' && len + 1 < cap)
        buf[len++] = (char)c;
      c = stream_getc(sc);
      if (c == -2) {
        buf[len] = '\0';
        return -2;
      }
    }
    while (len > 0 && (buf[len - 1] == ' ' || buf[len - 1] == '\t'))
      len--;
  }
  buf[len] = '\0';
  return (int)len;
}

int stream_eof(int ch)
{
  struct stream_chan *sc = get_chan(ch);
  if (!sc || !(sc->flags & STRM_FLAG_OPEN))
    return -1;
  if (sc->rpos < sc->rlen)
    return 0;
  if (sc->flags & STRM_FLAG_EOF)
    return 1;
  /* For regular files, peek-refill buffer so EOF(ch) is accurate before read */
  if (!(sc->flags & STRM_FLAG_SOCK) && (sc->flags & STRM_FLAG_READ)) {
    ssize_t n = read(sc->fd, sc->rbuf, sizeof(sc->rbuf));
    if (n <= 0) {
      if (n == 0 || errno != EINTR)
        sc->flags |= STRM_FLAG_EOF;
      return (sc->flags & STRM_FLAG_EOF) ? 1 : 0;
    }
    sc->rpos = 0;
    sc->rlen = (uint8_t)n;
    return 0;
  }
  return 0;
}
