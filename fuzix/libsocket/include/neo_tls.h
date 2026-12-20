#ifndef _NEO_TLS_H
#define _NEO_TLS_H

#include <stdint.h>

/* Connect a /dev/sock fd with host-terminated TLS (SNI = hostname). */
extern int neo_tls_connect(int fd, uint32_t ip_net, uint16_t port_net, const char *sni);
/* Resolve hostname to IPv4 (network byte order). Returns 0 on success, -1 on error. */
extern int neo_resolve(const char *host, uint32_t *ip_net_out);

#endif
