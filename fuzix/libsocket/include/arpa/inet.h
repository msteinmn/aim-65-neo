#ifndef _NEO_ARPA_INET_H
#define _NEO_ARPA_INET_H

#include <netinet/in.h>

extern int inet_aton(const char *cp, struct in_addr *inp);
extern in_addr_t inet_addr(const char *cp);
extern char *inet_ntoa(struct in_addr in);

#endif
