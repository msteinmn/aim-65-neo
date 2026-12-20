#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <neo_tls.h>

static void pump(int sfd)
{
    char buf[128];
    ssize_t n;
    /* Simple half-duplex/stdin-then-recv pump for scripting and interactive use */
    while ((n = read(0, buf, sizeof(buf))) > 0) {
        if (send(sfd, buf, (size_t)n, 0) < 0)
            break;
    }
    while ((n = recv(sfd, buf, sizeof(buf), 0)) > 0) {
        write(1, buf, (size_t)n);
    }
}

int main(int argc, char **argv)
{
    int sfd, cfd;
    struct sockaddr_in sin;
    uint32_t ip;
    int port;

    if (argc == 3 && strcmp(argv[1], "-l") == 0) {
        socklen_t slen = sizeof(sin);
        port = atoi(argv[2]);
        sfd = socket(AF_INET, SOCK_STREAM, 0);
        if (sfd < 0) { perror("socket"); return 1; }
        memset(&sin, 0, sizeof(sin));
        sin.sin_family = AF_INET;
        sin.sin_addr.s_addr = INADDR_ANY;
        sin.sin_port = htons((uint16_t)port);
        if (bind(sfd, (struct sockaddr *)&sin, sizeof(sin)) < 0) { perror("bind"); close(sfd); return 1; }
        if (listen(sfd, 2) < 0) { perror("listen"); close(sfd); return 1; }
        cfd = accept(sfd, (struct sockaddr *)&sin, &slen);
        if (cfd < 0) { perror("accept"); close(sfd); return 1; }
        {
            char buf[128];
            ssize_t n;
            while ((n = recv(cfd, buf, sizeof(buf), 0)) > 0)
                write(1, buf, (size_t)n);
        }
        close(cfd);
        close(sfd);
        return 0;
    }

    if (argc != 3) {
        fprintf(stderr, "Usage: nc <host> <port> | nc -l <port>\n");
        return 2;
    }
    if (neo_resolve(argv[1], &ip) < 0) {
        fprintf(stderr, "nc: cannot resolve %s\n", argv[1]);
        return 1;
    }
    port = atoi(argv[2]);
    sfd = socket(AF_INET, SOCK_STREAM, 0);
    if (sfd < 0) { perror("socket"); return 1; }
    memset(&sin, 0, sizeof(sin));
    sin.sin_family = AF_INET;
    sin.sin_addr.s_addr = ip;
    sin.sin_port = htons((uint16_t)port);
    if (connect(sfd, (struct sockaddr *)&sin, sizeof(sin)) < 0) {
        perror("connect");
        close(sfd);
        return 1;
    }
    pump(sfd);
    close(sfd);
    return 0;
}
