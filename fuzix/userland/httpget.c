#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <neo_tls.h>

int main(int argc, char **argv)
{
    const char *out_path = NULL;
    const char *url = NULL;
    const char *p, *slash, *colon;
    int use_tls = 0;
    uint16_t port = 80U;
    char host[64];
    const char *path = "/";
    uint32_t ip;
    int sfd, ofd = 1;
    char req[256];
    char buf[128];
    int hdr_done = 0;
    char tail[4] = {0, 0, 0, 0};
    ssize_t n;

    if (argc == 2) {
        url = argv[1];
    } else if (argc == 4 && strcmp(argv[1], "-o") == 0) {
        out_path = argv[2];
        url = argv[3];
    } else {
        fprintf(stderr, "Usage: httpget [-o file] http[s]://host[:port]/path\n");
        return 2;
    }

    if (strncmp(url, "https://", 8) == 0) {
        use_tls = 1;
        port = 443U;
        p = url + 8;
    } else if (strncmp(url, "http://", 7) == 0) {
        p = url + 7;
    } else {
        fprintf(stderr, "httpget: unsupported scheme\n");
        return 2;
    }

    slash = strchr(p, '/');
    if (slash) {
        path = slash;
    } else {
        slash = p + strlen(p);
    }
    colon = strchr(p, ':');
    if (colon && colon < slash) {
        size_t hlen = (size_t)(colon - p);
        if (hlen >= sizeof(host)) hlen = sizeof(host) - 1;
        memcpy(host, p, hlen);
        host[hlen] = 0;
        port = (uint16_t)atoi(colon + 1);
    } else {
        size_t hlen = (size_t)(slash - p);
        if (hlen >= sizeof(host)) hlen = sizeof(host) - 1;
        memcpy(host, p, hlen);
        host[hlen] = 0;
    }

    if (neo_resolve(host, &ip) < 0) {
        fprintf(stderr, "httpget: resolve failed for %s\n", host);
        return 1;
    }
    sfd = socket(AF_INET, SOCK_STREAM, 0);
    if (sfd < 0) { perror("socket"); return 1; }

    if (use_tls) {
        if (neo_tls_connect(sfd, ip, htons(port), host) < 0) {
            perror("tls_connect");
            close(sfd);
            return 1;
        }
    } else {
        struct sockaddr_in sin;
        memset(&sin, 0, sizeof(sin));
        sin.sin_family = AF_INET;
        sin.sin_addr.s_addr = ip;
        sin.sin_port = htons(port);
        if (connect(sfd, (struct sockaddr *)&sin, sizeof(sin)) < 0) {
            perror("connect");
            close(sfd);
            return 1;
        }
    }

    if (out_path) {
        ofd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (ofd < 0) { perror(out_path); close(sfd); return 1; }
    }

    sprintf(req, "GET %s HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n", path, host);
    if (send(sfd, req, strlen(req), 0) < 0) {
        perror("send");
        if (out_path) close(ofd);
        close(sfd);
        return 1;
    }

    while ((n = recv(sfd, buf, sizeof(buf), 0)) > 0) {
        ssize_t i;
        if (hdr_done) {
            write(ofd, buf, (size_t)n);
            continue;
        }
        for (i = 0; i < n; i++) {
            tail[0] = tail[1]; tail[1] = tail[2]; tail[2] = tail[3]; tail[3] = buf[i];
            if (tail[0] == '\r' && tail[1] == '\n' && tail[2] == '\r' && tail[3] == '\n') {
                hdr_done = 1;
                if (i + 1 < n)
                    write(ofd, buf + i + 1, (size_t)(n - i - 1));
                break;
            }
        }
    }

    if (out_path) close(ofd);
    close(sfd);
    return 0;
}
