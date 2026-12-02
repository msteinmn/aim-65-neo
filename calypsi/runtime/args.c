#include <stddef.h>
#include <stdint.h>

#define NEO_MAX_ARGS 16
#define NEO_CMD_MAX  80

extern uint8_t _InitialDBR;
extern void sd_copy_cmdline(char *buf, unsigned int size);

static char _arg_buf[NEO_CMD_MAX];
static char *_argv_ptrs[NEO_MAX_ARGS + 1];

char **_neo_argv;

int _neo_init_args(void) {
  int argc = 0;
  char *p;

  _argv_ptrs[0] = NULL;
  _neo_argv = _argv_ptrs;

  /* Only read SD_CMD_BUF when launched from SD-DOS (caller DBR == $1F) */
  if (_InitialDBR != 0x1Fu) {
    return 0;
  }

  sd_copy_cmdline(_arg_buf, sizeof(_arg_buf));
  p = _arg_buf;

  while (*p && argc < NEO_MAX_ARGS) {
    while (*p == ' ' || *p == '\t') {
      p++;
    }
    if (!*p) {
      break;
    }

    if (*p == '"') {
      p++;
      _argv_ptrs[argc++] = p;
      while (*p && *p != '"') {
        p++;
      }
      if (*p == '"') {
        *p++ = '\0';
      }
    } else {
      _argv_ptrs[argc++] = p;
      while (*p && *p != ' ' && *p != '\t') {
        p++;
      }
      if (*p) {
        *p++ = '\0';
      }
    }
  }

  _argv_ptrs[argc] = NULL;
  return argc;
}
