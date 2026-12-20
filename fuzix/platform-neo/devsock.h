#ifndef NEO_DEVSOCK_H
#define NEO_DEVSOCK_H

#include <stdint.h>

#define NEO_SOCK_SLOTS      4U
#define NEO_SOCK_RX_SIZE    256U
#define NEO_SOCK_MAX_CHUNK  60U
#define MUX_NET_CHAN        5U

/* Socket types / protocols */
#define NEO_SOCK_STREAM     1U
#define NEO_SOCK_DGRAM      2U

/* 65816 -> Host Channel 5 RPC opcodes */
#define NET_OP_OPEN         0x01U
#define NET_OP_CLOSE        0x02U
#define NET_OP_CONNECT      0x03U
#define NET_OP_TLS_CONNECT  0x04U
#define NET_OP_BIND         0x05U
#define NET_OP_LISTEN       0x06U
#define NET_OP_ACCEPT       0x07U
#define NET_OP_SEND         0x08U
#define NET_OP_SENDTO       0x09U
#define NET_OP_RESOLVE      0x0AU
#define NET_OP_CREDIT       0x0BU

/* Host -> 65816 Channel 5 events */
#define NET_EV_REPLY        0x81U
#define NET_EV_DATA         0x82U
#define NET_EV_DGRAM        0x83U
#define NET_EV_EOF          0x84U
#define NET_EV_ACCEPT_RDY   0x85U
#define NET_EV_CREDIT       0x86U

/* ioctl() commands for /dev/sock0..3 */
#define SOCK_IOC_BASE       0x1300U
#define SOCK_IOC_OPEN       (SOCK_IOC_BASE | 0x01U) /* uint8_t[2]: type, proto */
#define SOCK_IOC_CONNECT    (SOCK_IOC_BASE | 0x02U) /* uint8_t[6]: ip[4], port_be[2] */
#define SOCK_IOC_TLS_CONN   (SOCK_IOC_BASE | 0x03U) /* uint8_t[7+n]: ip[4], port_be[2], sni_len, sni[n] */
#define SOCK_IOC_BIND       (SOCK_IOC_BASE | 0x04U) /* uint8_t[6]: ip[4], port_be[2] */
#define SOCK_IOC_LISTEN     (SOCK_IOC_BASE | 0x05U) /* uint8_t[1]: backlog */
#define SOCK_IOC_ACCEPT     (SOCK_IOC_BASE | 0x06U) /* in: uint8_t child_slot; out: ip[4], port_be[2] */
#define SOCK_IOC_SENDTO     (SOCK_IOC_BASE | 0x07U) /* in: ip[4], port_be[2], data_len, data[n] */
#define SOCK_IOC_RECVFROM   (SOCK_IOC_BASE | 0x08U) /* reserved */
#define SOCK_IOC_RESOLVE    (SOCK_IOC_BASE | 0x09U) /* in: NUL-terminated host; out: ip[4] */

extern int sock_open(uint_fast8_t minor, uint16_t flag);
extern int sock_close(uint_fast8_t minor);
extern int sock_read(uint_fast8_t minor, uint_fast8_t rawflag, uint_fast8_t flag);
extern int sock_write(uint_fast8_t minor, uint_fast8_t rawflag, uint_fast8_t flag);
extern int sock_ioctl(uint_fast8_t minor, uarg_t request, char *data);

extern void neo_mux_net_rx(uint8_t type, uint8_t slot, uint8_t arg0, uint8_t arg1,
                           const uint8_t *pl, uint8_t plen);
extern void neo_mux_net_credit(uint16_t add_bytes);

#endif
