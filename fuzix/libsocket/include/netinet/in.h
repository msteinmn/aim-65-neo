#ifndef _NEO_NETINET_IN_H
#define _NEO_NETINET_IN_H

#include <stdint.h>
#include <sys/socket.h>

typedef uint16_t in_port_t;
typedef uint32_t in_addr_t;

struct in_addr {
    in_addr_t s_addr;
};

struct sockaddr_in {
    sa_family_t    sin_family;
    in_port_t      sin_port;
    struct in_addr sin_addr;
    uint8_t        sin_zero[8];
};

#define INADDR_ANY       ((in_addr_t)0x00000000UL)
#define INADDR_LOOPBACK  ((in_addr_t)0x7F000001UL)
#define INADDR_NONE      ((in_addr_t)0xFFFFFFFFUL)

extern uint16_t htons(uint16_t v);
extern uint16_t ntohs(uint16_t v);
extern uint32_t htonl(uint32_t v);
extern uint32_t ntohl(uint32_t v);

#endif
