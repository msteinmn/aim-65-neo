#ifndef _CPU_H
#define _CPU_H

#define uputp  uputw
#define _uputp _uputw
#define ugetp  ugetw
#define uputi  uputw
#define ugeti  ugetw

extern void *memcpy(void *, const void *, size_t);
extern void *memset(void *, int, size_t);
extern size_t strlen(const char *);

#define staticfast

extern uint16_t brk_limit(void);

typedef unsigned long clock_t;

typedef union {
    clock_t full;
    struct {
        uint16_t low;
        uint16_t high;
    } h;
} ticks_t;

#define used(x)        ((void)(x))
#define ntohs(x)       ((((x) & 0xFF) << 8) | (((x) & 0xFF00) >> 8))
#define le16_to_cpu(x) (x)
#define le32_to_cpu(x) (x)
#define cpu_to_le16(x) (x)
#define cpu_to_le32(x) (x)

#define __packed
#define barrier()      __asm(" nop")
#define __fastcall

#endif
