#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <aim65neo/monitor.h>

/* Upper SRAM staging bank ($1E:0000 - $1E:FFFF; Bank $1F is reserved for SD-DOS) */
#define STAGE_BASE_ADDR   0x1E0000UL
#define STAGE_MAX_BYTES   0x10000UL
#define IO_BUF_SIZE       512

/* SST39VF040 Flash window: 512 KB ($20:0000 - $27:FFFF) */
#define FLASH_MIN_ADDR    0x200000UL
#define FLASH_END_ADDR    0x280000UL

/*
 * Monitor ROM SST39VF040 burn routine (to be wired via monitor_vectors.s):
 *   - Erases all touched 4 KB sectors (30H + DQ6 toggle poll)
 *   - Programs bytes from src_addr to dst_addr (A0H + DQ6 toggle poll)
 *   - Relocks / exits to normal read mode
 *   - Returns 0 on success, non-zero on erase/program/timeout error.
 */
extern int monitor_flash_burn(uint32_t src_addr, uint32_t dst_addr, uint32_t length);

static unsigned char io_buf[IO_BUF_SIZE];

static void print_usage(void) {
  printf("USAGE: FLASHRAW [file.raw] [BB:AAAA]\n");
  printf("Stage a .raw image in Bank $1E, verify, burn to SST39VF040, and readback-check.\n");
}

static void print_hex2(unsigned int v) {
  static const char hex[] = "0123456789ABCDEF";
  uart_putc(hex[(v >> 4) & 0x0F]);
  uart_putc(hex[v & 0x0F]);
}

static void print_hex4(unsigned int v) {
  print_hex2((v >> 8) & 0xFF);
  print_hex2(v & 0xFF);
}

static void print_addr24(uint32_t addr) {
  print_hex2((unsigned int)((addr >> 16) & 0xFF));
  uart_putc(':');
  print_hex4((unsigned int)(addr & 0xFFFF));
}

static void print_u32(uint32_t val) {
  char tmp[12];
  int len = 0;
  if (val == 0UL) {
    uart_putc('0');
    return;
  }
  while (val > 0UL && len < 11) {
    tmp[len++] = (char)('0' + (unsigned int)(val % 10UL));
    val /= 10UL;
  }
  while (len > 0) {
    uart_putc(tmp[--len]);
  }
}

static int read_line(char *buf, int maxlen) {
  int pos = 0;
  for (;;) {
    int c = (unsigned char)uart_getc();
    if (c == 0x1B) { /* ESC abort */
      uart_puts("\r\n");
      return -1;
    }
    if (c == '\r' || c == '\n') {
      buf[pos] = '\0';
      uart_puts("\r\n");
      return pos;
    }
    if (c == 0x08 || c == 0x7F) {
      if (pos > 0) {
        pos--;
        uart_puts("\b \b");
      }
      continue;
    }
    if (c >= 0x20 && c < 0x7F && pos < maxlen - 1) {
      buf[pos++] = (char)c;
      uart_putc((char)c);
    }
  }
}

static int prompt_yn(const char *msg) {
  printf("%s (Y/N): ", msg);
  for (;;) {
    int c = (unsigned char)uart_getc();
    if (c == 'y' || c == 'Y') {
      uart_puts("Y\r\n");
      return 1;
    }
    if (c == 'n' || c == 'N' || c == 0x1B) {
      uart_puts("N\r\n");
      return 0;
    }
  }
}

static int parse_hex24(const char *s, uint32_t *out) {
  uint32_t val = 0;
  int digits = 0;

  if (!s || !*s) {
    return 0;
  }
  if (s[0] == '$') {
    s++;
  } else if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
    s += 2;
  }

  while (*s) {
    char c = *s++;
    unsigned int d;
    if (c == ':') {
      continue;
    }
    if (c >= '0' && c <= '9') {
      d = (unsigned int)(c - '0');
    } else if (c >= 'a' && c <= 'f') {
      d = (unsigned int)(c - 'a' + 10);
    } else if (c >= 'A' && c <= 'F') {
      d = (unsigned int)(c - 'A' + 10);
    } else {
      return 0;
    }
    if (digits >= 6) {
      return 0;
    }
    val = (val << 4) | (uint32_t)d;
    digits++;
  }

  if (digits < 5 || digits > 6) {
    return 0;
  }
  *out = val;
  return 1;
}

/*
 * Statistical 16-bit JSR ($20) / JMP ($4C) sanity check:
 * Compares 16-bit absolute targets against [dst_16, dst_16 + len).
 * Expects internal_count >= external_count for a block linked at dst_16.
 */
static void scan_jsr_jmp_stats(const unsigned char *buf, uint32_t len,
                               uint32_t dst_addr,
                               unsigned int *internal_out,
                               unsigned int *external_out) {
  uint32_t start16 = dst_addr & 0xFFFFUL;
  uint32_t end16 = start16 + len;
  uint32_t i = 0;
  unsigned int internal = 0;
  unsigned int external = 0;

  if (end16 > 0x10000UL) {
    end16 = 0x10000UL;
  }

  while (i + 2UL < len) {
    unsigned char op = buf[i];
    if (op == 0x20 || op == 0x4C) {
      uint32_t target = (uint32_t)buf[i + 1UL] | ((uint32_t)buf[i + 2UL] << 8);
      if (target >= start16 && target < end16) {
        internal++;
      } else {
        external++;
      }
      i += 3UL;
    } else {
      i++;
    }
  }

  *internal_out = internal;
  *external_out = external;
}

int main(int argc, char **argv) {
  char fname[80];
  char addr_str[16];
  uint32_t flash_addr = 0;
  uint32_t file_len = 0;
  unsigned int cksum = 0;
  unsigned int internal_calls = 0;
  unsigned int external_calls = 0;
  unsigned char *stage_ptr = (unsigned char *)STAGE_BASE_ADDR;
  volatile unsigned char *flash_ptr;
  FILE *fp;
  size_t n;
  uint32_t i;
  int rc;

  if (argc >= 2 && (strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0)) {
    print_usage();
    return 0;
  }

  if (argc >= 2) {
    strncpy(fname, argv[1], sizeof(fname) - 1);
    fname[sizeof(fname) - 1] = '\0';
  } else {
    printf("RAW FILE: ");
    if (read_line(fname, sizeof(fname)) <= 0) {
      printf("ABORTED.\n");
      return 1;
    }
  }

  if (argc >= 3) {
    strncpy(addr_str, argv[2], sizeof(addr_str) - 1);
    addr_str[sizeof(addr_str) - 1] = '\0';
  } else {
    printf("FLASH ADDR (BB:AAAA): ");
    if (read_line(addr_str, sizeof(addr_str)) <= 0) {
      printf("ABORTED.\n");
      return 1;
    }
  }

  if (!parse_hex24(addr_str, &flash_addr)) {
    printf("INVALID 24-BIT HEX ADDRESS: %s\n", addr_str);
    return 1;
  }

  if (flash_addr < FLASH_MIN_ADDR || flash_addr >= FLASH_END_ADDR) {
    printf("ADDRESS OUTSIDE SST39VF040 FLASH ($20:0000-$27:FFFF): ");
    print_addr24(flash_addr);
    printf("\n");
    return 1;
  }

  /* 1. Load .raw file into Bank $1E staging buffer */
  fp = fopen(fname, "rb");
  if (!fp) {
    printf("CANNOT OPEN: %s\n", fname);
    return 1;
  }

  while ((n = fread(io_buf, 1, IO_BUF_SIZE, fp)) > 0) {
    if (file_len + (uint32_t)n > STAGE_MAX_BYTES) {
      fclose(fp);
      printf("FILE EXCEEDS 64KB STAGING BUFFER.\n");
      return 1;
    }
    for (i = 0; i < (uint32_t)n; i++) {
      unsigned char b = io_buf[i];
      stage_ptr[file_len + i] = b;
      cksum = (cksum + (unsigned int)b) & 0xFFFFU;
    }
    file_len += (uint32_t)n;
  }
  fclose(fp);

  if (file_len == 0UL) {
    printf("EMPTY FILE: %s\n", fname);
    return 1;
  }

  if (flash_addr + file_len > FLASH_END_ADDR) {
    printf("IMAGE OVERFLOWS SST39VF040 FLASH END ($27:FFFF).\n");
    return 1;
  }

  /* 2. Statistical 16-bit JSR/JMP sanity check */
  scan_jsr_jmp_stats(stage_ptr, file_len, flash_addr, &internal_calls, &external_calls);

  printf("\nFILE:    %s (", fname);
  print_u32(file_len);
  printf(" BYTES, CKSUM=$");
  print_hex4(cksum);
  printf(")\nTARGET:  ");
  print_addr24(flash_addr);
  printf(" .. ");
  print_addr24(flash_addr + file_len - 1UL);
  printf("\nJSR/JMP: INTERNAL=%u  EXTERNAL=%u\n", internal_calls, external_calls);

  if (external_calls > internal_calls) {
    printf("WARN: MORE EXTERNAL (%u) THAN INTERNAL (%u) 16-BIT JSR/JMP CALLS.\n",
           external_calls, internal_calls);
    printf("      WRONG LOAD ADDRESS OR UNLINKED REGION?\n");
    if (!prompt_yn("OVERRIDE & CONTINUE")) {
      printf("ABORTED.\n");
      return 1;
    }
  }

  if (!prompt_yn("BURN TO FLASH")) {
    printf("ABORTED.\n");
    return 1;
  }

  /* 3. Call Monitor SST39VF040 burn routine */
  printf("BURNING...\n");
  rc = monitor_flash_burn(STAGE_BASE_ADDR, flash_addr, file_len);
  if (rc != 0) {
    printf("FLASH BURN FAILED (ERR=%d)\n", rc);
    return 1;
  }

  /* 4. Byte-for-byte readback verification */
  printf("VERIFYING...\n");
  flash_ptr = (volatile unsigned char *)flash_addr;
  for (i = 0; i < file_len; i++) {
    unsigned char got = flash_ptr[i];
    unsigned char exp = stage_ptr[i];
    if (got != exp) {
      printf("VERIFY FAIL AT ");
      print_addr24(flash_addr + i);
      printf(" (EXP=$");
      print_hex2(exp);
      printf(" GOT=$");
      print_hex2(got);
      printf(")\n");
      return 1;
    }
  }

  printf("VERIFY OK (");
  print_u32(file_len);
  printf(" BYTES MATCH).\n");
  return 0;
}
