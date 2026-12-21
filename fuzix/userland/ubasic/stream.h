#ifndef __UBASIC_STREAM_H__
#define __UBASIC_STREAM_H__

#include <stddef.h>
#include <stdint.h>

#define STREAM_MAX_CHANNELS 8

void stream_init(void);
void stream_close_all(void);

/* Open channel 1..8 on file path or tcp:// / tls:// / udp:// URI.
   Returns 0 on success, -1 on bad channel/args, -2 on open/connect failure. */
int stream_open(int ch, const char *target, const char *mode);
int stream_close(int ch);
int stream_is_open(int ch);

/* Write helpers (buffered). Return 0 on success, -1 on error. */
int stream_putc(int ch, char c);
int stream_flush(int ch);

/* Read helpers (buffered).
   Return >= 0 length, -1 on EOF, -2 on EINTR (BREAK), -3 on error. */
int stream_read_line(int ch, char *buf, size_t cap);
int stream_read_field(int ch, char *buf, size_t cap, int *was_quoted);

/* Returns 1 at EOF, 0 if more data available, -1 if channel not open. */
int stream_eof(int ch);

#endif /* __UBASIC_STREAM_H__ */
