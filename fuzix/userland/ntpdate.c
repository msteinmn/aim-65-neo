#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <neo_tls.h>

#define NTP_EPOCH_DELTA 2208988800UL

int main(int argc, char **argv)
{
    const char *host = (argc >= 2) ? argv[1] : "pool.ntp.org";
    uint16_t port = (argc >= 3) ? (uint16_t)atoi(argv[2]) : 123U;
    uint32_t ip, ntp_sec, unix_sec;
    uint8_t pkt[48];
    struct sockaddr_in dst, src;
    socklen_t slen = sizeof(src);
    int fd;
    ssize_t n;
    time_t t;

    if (neo_resolve(host, &ip) < 0) {
        fprintf(stderr, "ntpdate: resolve failed for %s\n", host);
        return 1;
    }
    fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) { perror("socket"); return 1; }

    memset(pkt, 0, sizeof(pkt));
    pkt[0] = 0x1BU; /* LI=0, VN=3, Mode=3 (client) */

    memset(&dst, 0, sizeof(dst));
    dst.sin_family = AF_INET;
    dst.sin_addr.s_addr = ip;
    dst.sin_port = htons(port);

    if (sendto(fd, pkt, sizeof(pkt), 0, (struct sockaddr *)&dst, sizeof(dst)) < 0) {
        perror("sendto");
        close(fd);
        return 1;
    }
    n = recvfrom(fd, pkt, sizeof(pkt), 0, (struct sockaddr *)&src, &slen);
    close(fd);
    if (n < 48) {
        fprintf(stderr, "ntpdate: short reply (%d bytes)\n", (int)n);
        return 1;
    }
    ntp_sec = ((uint32_t)pkt[40] << 24) | ((uint32_t)pkt[41] << 16) |
              ((uint32_t)pkt[42] << 8)  | (uint32_t)pkt[43];
    if (ntp_sec < NTP_EPOCH_DELTA) {
        fprintf(stderr, "ntpdate: invalid timestamp\n");
        return 1;
    }
    unix_sec = ntp_sec - NTP_EPOCH_DELTA;
    t = (time_t)unix_sec;
    if (stime(&t) < 0) {
        perror("stime");
        return 1;
    }
    printf("ntpdate: synced epoch=%lu\n", (unsigned long)unix_sec);
    return 0;
}
