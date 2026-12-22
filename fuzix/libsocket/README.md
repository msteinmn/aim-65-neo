# FUZIX User-Space Socket & TLS Library (`fuzix/libsocket/`)

`fuzix/libsocket/` implements a compact **POSIX/BSD-style socket API** plus **host-terminated TLS and DNS resolution** for FUZIX userland applications on the AIM-65 NEO. It compiles into **`fuzix/build/libc/libsocket.a`** via `fuzix/tools/build_libc.py`.

---

## Directory Layout

| Path | Lines | Purpose |
|---|---:|---|
| `neo_socket.c` | 322 | Socket/DNS/TLS implementation backed by `/dev/sock0..3` (`platform-neo/devsock.c`) and `SOCK_IOC_*` `ioctl()` calls. |
| `include/sys/socket.h` | 40 | `AF_INET`, `SOCK_STREAM`, `SOCK_DGRAM`, `IPPROTO_TCP`/`UDP`, `SO_REUSEADDR`, `struct sockaddr`, and `socket`, `connect`, `bind`, `listen`, `accept`, `send`, `recv`, `sendto`, `recvfrom`, `setsockopt`. |
| `include/netinet/in.h` | 30 | `in_port_t`, `in_addr_t`, `struct in_addr`, `struct sockaddr_in`, `INADDR_ANY`, `htons`/`ntohs`/`htonl`/`ntohl`. |
| `include/arpa/inet.h` | 10 | `inet_aton()`, `inet_addr()`, `inet_ntoa()`. |
| `include/netdb.h` | 18 | `struct hostent` and `gethostbyname()`. |
| `include/neo_tls.h` | 11 | AIM-65 NEO extensions: `neo_tls_connect(int fd, uint32_t ip_net, uint16_t port_net, const char *sni)` and `neo_resolve(const char *host, uint32_t *ip_net_out)`. |

---

## Architecture & How It Works

```text
Userland app (nc / httpget / ntpdate / ubasic)
        |  POSIX socket() / connect() / send() / recv() / neo_tls_connect()
        v
fuzix/libsocket/neo_socket.c  (libsocket.a)
        |  open("/dev/sockN") + ioctl(SOCK_IOC_*) + read()/write()/close()
        v
fuzix/platform-neo/devsock.c  (4 slots: /dev/sock0..3)
        |  COBS-framed NEO-MUX v1 channel 5 (MUX_NET_CHAN = 5)
        v
Host NEO-MUX bridge / companion MCU (TCP, UDP, DNS, TLS termination)
```

* **Slot allocation:** `socket()` scans `/dev/sock0` through `/dev/sock3` (4 concurrent sockets system-wide, `NEO_SOCK_SLOTS = 4`) and issues `SOCK_IOC_OPEN` with `(type, proto)`.
* **Control plane (`ioctl`):** `connect()` → `SOCK_IOC_CONNECT`, `neo_tls_connect()` → `SOCK_IOC_TLS_CONN` (passes IPv4, port, and SNI hostname to the host TLS stack), `bind()` → `SOCK_IOC_BIND`, `listen()` → `SOCK_IOC_LISTEN`, `accept()` → `SOCK_IOC_ACCEPT`, `sendto()` → `SOCK_IOC_SENDTO`, and `neo_resolve()`/`gethostbyname()` → `SOCK_IOC_RESOLVE`.
* **Data plane:** Stream `send()`/`recv()` map directly to `write()`/`read()` on the `/dev/sockN` file descriptor with 60-byte NEO-MUX chunking (`NEO_SOCK_MAX_CHUNK = 60`) and credit-based flow control.
* **Host-terminated TLS:** Offloads TLS handshake and cryptography to the NEO-MUX host so 65C816 applications (`/bin/httpget`, `/bin/ubasic`) can talk to HTTPS/TLS endpoints in a few kilobytes of RAM.

---

## Consumers, Building & Testing

* **Userland tools linking `libsocket.a`:** `/bin/nc`, `/bin/ntpdate`, `/bin/httpget`, and `/bin/ubasic`.
* **Rebuild:** `make -C fuzix PYTHON=.venv/bin/python3 libc` (headers are staged automatically into `fuzix/build/libc/include/`).
* **Tests:**
  ```bash
  .venv/bin/pytest -p no:sugar -v tests/test_fuzix_net.py tests/test_fuzix_ubasic_net.py
  ```
