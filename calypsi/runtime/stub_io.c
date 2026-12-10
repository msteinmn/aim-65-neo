#include <calypsi/stubs.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

/* File descriptors:
 *   0 = stdin  (UART_A blocking RX)
 *   1 = stdout (UART_A blocking TX)
 *   2 = stderr (UART_A blocking TX)
 *   3 = SD-DOS input stream slot 0
 *   4 = SD-DOS input stream slot 1
 *   5 = SD-DOS output stream slot 0
 *   6 = SD-DOS output stream slot 1
 */
#define FD_SD_IN_BASE   3
#define FD_SD_OUT_BASE  5
#define NUM_SD_SLOTS    2

static bool sd_in_active[NUM_SD_SLOTS];
static bool sd_out_active[NUM_SD_SLOTS];
static long sd_in_pos[NUM_SD_SLOTS];
static long sd_out_pos[NUM_SD_SLOTS];

void uart_puts(const char *s) {
  while (*s) {
    if (*s == '\n') {
      uart_putc('\r');
    }
    uart_putc(*s++);
  }
}

int _Stub_open(const char *path, int oflag, ...) {
  int slot;
  if (!path || !*path) {
    return -EINVAL;
  }

  int acc = oflag & (O_RDONLY | O_WRONLY | O_RDWR);
  if (acc == O_WRONLY || acc == O_RDWR || (oflag & (O_CREAT | O_APPEND))) {
    for (slot = 0; slot < NUM_SD_SLOTS; slot++) {
      if (!sd_out_active[slot]) {
        int rc;
        sd_set_active_fd((uint8_t)slot);
        if (oflag & O_APPEND) {
          rc = sd_open_append(path);
        } else {
          rc = sd_open_out(path);
        }
        if (rc < 0) {
          return -EIO;
        }
        sd_out_active[slot] = true;
        sd_out_pos[slot] = (oflag & O_APPEND) ? (long)sd_get_out_pos() : 0;
        return FD_SD_OUT_BASE + slot;
      }
    }
    return -EMFILE;
  }

  for (slot = 0; slot < NUM_SD_SLOTS; slot++) {
    if (!sd_in_active[slot]) {
      int rc;
      sd_set_active_fd((uint8_t)slot);
      rc = sd_open_in(path);
      if (rc < 0) {
        return -ENOENT;
      }
      sd_in_active[slot] = true;
      sd_in_pos[slot] = 0;
      return FD_SD_IN_BASE + slot;
    }
  }
  return -EMFILE;
}

int _Stub_close(int fd) {
  if (fd >= FD_SD_IN_BASE && fd < FD_SD_IN_BASE + NUM_SD_SLOTS) {
    int slot = fd - FD_SD_IN_BASE;
    if (!sd_in_active[slot]) {
      return -EBADF;
    }
    sd_set_active_fd((uint8_t)slot);
    sd_close_in();
    sd_in_active[slot] = false;
    sd_in_pos[slot] = 0;
    return 0;
  }
  if (fd >= FD_SD_OUT_BASE && fd < FD_SD_OUT_BASE + NUM_SD_SLOTS) {
    int slot = fd - FD_SD_OUT_BASE;
    int rc;
    if (!sd_out_active[slot]) {
      return -EBADF;
    }
    sd_set_active_fd((uint8_t)slot);
    rc = sd_close_out();
    sd_out_active[slot] = false;
    sd_out_pos[slot] = 0;
    return (rc < 0) ? -EIO : 0;
  }
  return 0;
}

size_t _Stub_read(int fd, void *buf, size_t count) {
  uint8_t *dst = (uint8_t *)buf;
  size_t n = 0;

  if (fd == 0) {
    while (n < count) {
      char c = uart_getc();
      if (c == '\r') {
        c = '\n';
      }
      dst[n++] = (uint8_t)c;
      if (c == '\n') {
        break;
      }
    }
    return n;
  }

  if (fd >= FD_SD_IN_BASE && fd < FD_SD_IN_BASE + NUM_SD_SLOTS) {
    int slot = fd - FD_SD_IN_BASE;
    if (!sd_in_active[slot]) {
      return (size_t)-EBADF;
    }
    sd_set_active_fd((uint8_t)slot);
    n = sd_read_block(dst, count);
    sd_in_pos[slot] += (long)n;
    return n;
  }

  return (size_t)-EBADF;
}

size_t _Stub_write(int fd, const void *buf, size_t count) {
  const uint8_t *src = (const uint8_t *)buf;
  size_t n = 0;

  if (fd == 1 || fd == 2) {
    while (n < count) {
      char c = (char)src[n++];
      if (c == '\n') {
        uart_putc('\r');
      }
      uart_putc(c);
    }
    return n;
  }

  if (fd >= FD_SD_OUT_BASE && fd < FD_SD_OUT_BASE + NUM_SD_SLOTS) {
    int slot = fd - FD_SD_OUT_BASE;
    if (!sd_out_active[slot]) {
      return (size_t)-EBADF;
    }
    sd_set_active_fd((uint8_t)slot);
    n = sd_write_block(src, count);
    sd_out_pos[slot] += (long)n;
    return n;
  }

  return (size_t)-EBADF;
}

long _Stub_lseek(int fd, long offset, int whence) {
  if (fd >= FD_SD_IN_BASE && fd < FD_SD_IN_BASE + NUM_SD_SLOTS) {
    int slot = fd - FD_SD_IN_BASE;
    if (!sd_in_active[slot]) {
      return -EBADF;
    }
    if (whence == 1 && offset == 0) {
      return sd_in_pos[slot];
    }
    if (whence >= 0 && whence <= 2) {
      unsigned char buf[5];
      unsigned long u = (unsigned long)offset;
      buf[0] = (unsigned char)(u & 0xFF);
      buf[1] = (unsigned char)((u >> 8) & 0xFF);
      buf[2] = (unsigned char)((u >> 16) & 0xFF);
      buf[3] = (unsigned char)((u >> 24) & 0xFF);
      buf[4] = (unsigned char)whence;
      sd_set_active_fd((uint8_t)slot);
      if (_sd_seek_raw(buf) == 0) {
        unsigned long pos = (unsigned long)buf[0]
                          | ((unsigned long)buf[1] << 8)
                          | ((unsigned long)buf[2] << 16)
                          | ((unsigned long)buf[3] << 24);
        sd_in_pos[slot] = (long)pos;
        return sd_in_pos[slot];
      }
      return -EIO;
    }
  }
  if (fd >= FD_SD_OUT_BASE && fd < FD_SD_OUT_BASE + NUM_SD_SLOTS) {
    int slot = fd - FD_SD_OUT_BASE;
    if (sd_out_active[slot] && whence == 1 && offset == 0) {
      return sd_out_pos[slot];
    }
  }
  return -ESPIPE;
}

int _Stub_rename(const char *oldpath, const char *newpath) {
  return (sd_rename(oldpath, newpath) < 0) ? -EIO : 0;
}

int _Stub_remove(const char *path) {
  return (sd_unlink(path) < 0) ? -ENOENT : 0;
}

extern void _sd_get_out_pos_raw(unsigned char *buf4);

uint32_t sd_get_out_pos(void) {
  unsigned char buf[4];
  _sd_get_out_pos_raw(buf);
  return ((uint32_t)buf[0])
       | ((uint32_t)buf[1] << 8)
       | ((uint32_t)buf[2] << 16)
       | ((uint32_t)buf[3] << 24);
}

extern int _flash_burn_raw(const unsigned char *buf12);

int monitor_flash_burn(unsigned long src_addr, unsigned long dst_addr, unsigned long length) {
  unsigned char buf[12];
  buf[0]  = (unsigned char)(src_addr & 0xFFUL);
  buf[1]  = (unsigned char)((src_addr >> 8) & 0xFFUL);
  buf[2]  = (unsigned char)((src_addr >> 16) & 0xFFUL);
  buf[3]  = (unsigned char)((src_addr >> 24) & 0xFFUL);
  buf[4]  = (unsigned char)(dst_addr & 0xFFUL);
  buf[5]  = (unsigned char)((dst_addr >> 8) & 0xFFUL);
  buf[6]  = (unsigned char)((dst_addr >> 16) & 0xFFUL);
  buf[7]  = (unsigned char)((dst_addr >> 24) & 0xFFUL);
  buf[8]  = (unsigned char)(length & 0xFFUL);
  buf[9]  = (unsigned char)((length >> 8) & 0xFFUL);
  buf[10] = (unsigned char)((length >> 16) & 0xFFUL);
  buf[11] = (unsigned char)((length >> 24) & 0xFFUL);
  return _flash_burn_raw(buf);
}
