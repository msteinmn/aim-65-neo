#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "ubasic.h"
#include "store.h"
#include "stream.h"

static char active_file[128];

#if !defined(__CALYPSI__) && !defined(__FUZIX__)
static uint8_t host_peek_mem[65536];
#endif

value_t peek_function(value_t arg)
{
  uint16_t addr = (uint16_t)(int32_t)arg;
#if defined(__CALYPSI__)
  volatile uint8_t *p = (volatile uint8_t *)&ubasic_interactive;
  memcpy(&p, &addr, sizeof(uint16_t));
  return (value_t)(*p);
#else
  return (value_t)host_peek_mem[addr];
#endif
}

void poke_function(value_t arg, value_t value)
{
  uint16_t addr = (uint16_t)(int32_t)arg;
  uint8_t v = (uint8_t)(int)value;
#if defined(__CALYPSI__)
  if (addr >= 0x1000u && addr < 0xF000u) {
    volatile uint8_t *p = (volatile uint8_t *)&ubasic_interactive;
    memcpy(&p, &addr, sizeof(uint16_t));
    *p = v;
  }
#else
  host_peek_mem[addr] = v;
#endif
}

void clear_display(void)
{
  ubasic_flush();
  write(1, "\033[2J\033[H", 7);
}

int move_cursor(int x, int y)
{
  char seq[24];
  int n;
  if (x < 0) x = 0;
  if (y < 0) y = 0;
  ubasic_flush();
  n = snprintf(seq, sizeof(seq), "\033[%d;%dH", y + 1, x + 1);
  if (n > 0)
    write(1, seq, (size_t)n);
  return 1;
}

void begin_input(void) {}
void end_input(void) {}

static void sigint_handler(int sig)
{
  (void)sig;
  signal(SIGINT, sigint_handler);
  ubasic_brk_flag = 1;
}

static void put_str(int fd, const char *s)
{
  write(fd, s, strlen(s));
}

static void put_ready(void)
{
  ubasic_flush();
  write(1, "READY.\n", 7);
}

static const char *skip_ws(const char *p)
{
  while (*p == ' ' || *p == '\t')
    p++;
  return p;
}

/* Match REPL command keyword at word boundary (not followed by alnum, '$', or '='). */
static int match_cmd(const char *line, const char *kw, const char **arg_out)
{
  size_t klen = strlen(kw);
  const char *after;
  if (strncasecmp(line, kw, klen) != 0)
    return 0;
  after = line + klen;
  if (isalnum((unsigned char)*after) || *after == '$')
    return 0;
  after = skip_ws(after);
  if (*after == '=')
    return 0;
  if (arg_out)
    *arg_out = after;
  return 1;
}

/* Parse optional range: "", "100", "100-200", "100-", "-200", "100,200". */
static int parse_range(const char *arg, line_t *first, line_t *last, int allow_empty)
{
  const char *p = skip_ws(arg);
  unsigned long v;

  if (*p == '\0' || *p == '\n' || *p == '\r') {
    if (!allow_empty)
      return -1;
    *first = 1;
    *last = 65534u;
    return 0;
  }

  if (*p == '-') {
    *first = 1;
    p = skip_ws(p + 1);
    if (!isdigit((unsigned char)*p))
      return -1;
    v = 0;
    while (isdigit((unsigned char)*p)) {
      v = v * 10ul + (unsigned long)(*p++ - '0');
      if (v > 65534ul) return -1;
    }
    p = skip_ws(p);
    if (*p != '\0' && *p != '\n' && *p != '\r')
      return -1;
    *last = (line_t)v;
    return (*last >= 1) ? 0 : -1;
  }

  if (!isdigit((unsigned char)*p))
    return -1;
  v = 0;
  while (isdigit((unsigned char)*p)) {
    v = v * 10ul + (unsigned long)(*p++ - '0');
    if (v > 65534ul) return -1;
  }
  if (v == 0)
    return -1;
  *first = (line_t)v;
  p = skip_ws(p);

  if (*p == '\0' || *p == '\n' || *p == '\r') {
    *last = *first;
    return 0;
  }
  if (*p != '-' && *p != ',')
    return -1;
  p = skip_ws(p + 1);
  if (*p == '\0' || *p == '\n' || *p == '\r') {
    *last = 65534u;
    return 0;
  }
  if (!isdigit((unsigned char)*p))
    return -1;
  v = 0;
  while (isdigit((unsigned char)*p)) {
    v = v * 10ul + (unsigned long)(*p++ - '0');
    if (v > 65534ul) return -1;
  }
  p = skip_ws(p);
  if (*p != '\0' && *p != '\n' && *p != '\r')
    return -1;
  *last = (line_t)v;
  return (*last >= *first) ? 0 : -1;
}

static int parse_filename(const char *arg, char *out, size_t out_sz)
{
  const char *p = skip_ws(arg);
  size_t len = 0;

  if (*p == '\0' || *p == '\n' || *p == '\r') {
    if (active_file[0] == '\0')
      return -1;
    strncpy(out, active_file, out_sz - 1);
    out[out_sz - 1] = '\0';
    return 0;
  }
  if (*p == '"') {
    p++;
    while (*p && *p != '"' && *p != '\n' && *p != '\r') {
      if (len + 1 < out_sz)
        out[len++] = *p;
      p++;
    }
    if (*p != '"')
      return -1;
    p = skip_ws(p + 1);
    if (*p != '\0' && *p != '\n' && *p != '\r')
      return -1;
  } else {
    while (*p && *p != ' ' && *p != '\t' && *p != '\n' && *p != '\r') {
      if (len + 1 < out_sz)
        out[len++] = *p;
      p++;
    }
    p = skip_ws(p);
    if (*p != '\0' && *p != '\n' && *p != '\r')
      return -1;
  }
  if (len == 0)
    return -1;
  out[len] = '\0';
  return 0;
}

/* Returns >= 0 byte length, -1 on EOF, -2 on SIGINT break. */
static int read_repl_line(char *buf, size_t cap)
{
  size_t pos = 0;
  for (;;) {
    char c;
    int r = (int)read(0, &c, 1);
    if (r < 0) {
      if (errno == EINTR) {
        ubasic_brk_flag = 0;
        return -2;
      }
      return -1;
    }
    if (r == 0) {
      if (pos == 0)
        return -1;
      break;
    }
    if (c == '\r')
      continue;
    if (c == '\n')
      break;
    if (pos + 2 < cap)
      buf[pos++] = c;
  }
  buf[pos] = '\n';
  buf[pos + 1] = '\0';
  return (int)pos;
}

static void run_stored_program(line_t start_line)
{
  if (store_line_count() == 0 && start_line == 0)
    return;
  ubasic_init(store_text());
  if (start_line > 0)
    ubasic_goto_line(start_line);
  while (!ubasic_finished())
    ubasic_run();
  ubasic_flush();
}

static void repl_loop(void)
{
  static char linebuf[256];
  static char pathbuf[128];

  ubasic_interactive = 1;
  if (isatty(0))
    put_str(1, "uBASIC 1.0 (AIM-65 NEO IEEE-754)\n");
  put_ready();

  for (;;) {
    const char *p, *arg;
    int len;

    ubasic_brk_flag = 0;
    len = read_repl_line(linebuf, sizeof(linebuf));
    if (len == -2) {
      write(1, "\n", 1);
      put_ready();
      continue;
    }
    if (len < 0)
      break;

    p = skip_ws(linebuf);
    if (*p == '\n' || *p == '\0')
      continue;

    /* Numbered line -> insert / replace / delete in program store */
    if (isdigit((unsigned char)*p)) {
      unsigned long num = 0;
      while (isdigit((unsigned char)*p)) {
        num = num * 10ul + (unsigned long)(*p - '0');
        if (num > 65534ul) {
          num = 0;
          break;
        }
        p++;
      }
      if (num == 0) {
        put_str(2, "Illegal line number error.\n");
        put_ready();
        continue;
      }
      if (store_set_line((line_t)num, p) < 0) {
        put_str(2, "Out of memory error.\n");
        put_ready();
      }
      continue;
    }

    if (match_cmd(p, "BYE", &arg) || match_cmd(p, "QUIT", &arg) ||
        match_cmd(p, "EXIT", &arg) || match_cmd(p, "SYSTEM", &arg)) {
      ubasic_flush();
      break;
    }

    if (match_cmd(p, "NEW", &arg)) {
      store_clear();
      ubasic_clear_vars();
      active_file[0] = '\0';
      put_ready();
      continue;
    }

    if (match_cmd(p, "CLEAR", &arg)) {
      ubasic_clear_vars();
      put_ready();
      continue;
    }

    if (match_cmd(p, "LIST", &arg)) {
      line_t first, last;
      if (parse_range(arg, &first, &last, 1) < 0)
        put_str(2, "Syntax error.\n");
      else
        store_list(first, last, 1);
      put_ready();
      continue;
    }

    if (match_cmd(p, "DELETE", &arg) || match_cmd(p, "DEL", &arg)) {
      line_t first, last;
      if (parse_range(arg, &first, &last, 0) < 0)
        put_str(2, "Syntax error.\n");
      else
        store_delete_range(first, last);
      put_ready();
      continue;
    }

    if (match_cmd(p, "LOAD", &arg)) {
      if (parse_filename(arg, pathbuf, sizeof(pathbuf)) < 0) {
        put_str(2, "Missing filename error.\n");
      } else if (store_load(pathbuf) < 0) {
        perror(pathbuf);
      } else {
        ubasic_clear_vars();
        strncpy(active_file, pathbuf, sizeof(active_file) - 1);
        active_file[sizeof(active_file) - 1] = '\0';
      }
      put_ready();
      continue;
    }

    if (match_cmd(p, "SAVE", &arg)) {
      if (parse_filename(arg, pathbuf, sizeof(pathbuf)) < 0) {
        put_str(2, "Missing filename error.\n");
      } else if (store_save(pathbuf) < 0) {
        perror(pathbuf);
      } else {
        strncpy(active_file, pathbuf, sizeof(active_file) - 1);
        active_file[sizeof(active_file) - 1] = '\0';
      }
      put_ready();
      continue;
    }

    if (match_cmd(p, "MEM", &arg)) {
      char mbuf[64];
      int n = snprintf(mbuf, sizeof(mbuf), "%u lines, %u bytes used\n",
                       (unsigned int)store_line_count(),
                       (unsigned int)store_text_len());
      if (n > 0)
        write(1, mbuf, (size_t)n);
      put_ready();
      continue;
    }

    if (match_cmd(p, "RUN", &arg)) {
      line_t start = 0;
      if (*arg != '\0' && *arg != '\n' && *arg != '\r') {
        line_t last;
        if (parse_range(arg, &start, &last, 0) < 0 || start != last) {
          put_str(2, "Syntax error.\n");
          put_ready();
          continue;
        }
      }
      if (setjmp(ubasic_err_jmp) == 0)
        run_stored_program(start);
      put_ready();
      continue;
    }

    if (match_cmd(p, "CONT", &arg)) {
      if (setjmp(ubasic_err_jmp) == 0)
        ubasic_cont();
      put_ready();
      continue;
    }

    /* Immediate (direct) BASIC statement(s) */
    if (setjmp(ubasic_err_jmp) == 0)
      ubasic_exec_immediate(p);
    put_ready();
  }
}

int main(int argc, char *argv[])
{
  int interactive_flag = 0;
  const char *eval_expr = NULL;
  const char *file_arg = NULL;
  int i;

  store_init();
  stream_init();
  signal(SIGINT, sigint_handler);

  for (i = 1; i < argc; i++) {
    if (strcmp(argv[i], "-i") == 0) {
      interactive_flag = 1;
    } else if (strcmp(argv[i], "-e") == 0 && i + 1 < argc) {
      eval_expr = argv[++i];
    } else if (argv[i][0] == '-') {
      put_str(2, "Usage: ubasic [-i] [program.bas] | ubasic -e <stmt>\n");
      return 1;
    } else if (!file_arg) {
      file_arg = argv[i];
    } else {
      put_str(2, "Usage: ubasic [-i] [program.bas] | ubasic -e <stmt>\n");
      return 1;
    }
  }

  if (file_arg) {
    if (store_load(file_arg) < 0) {
      perror(file_arg);
      return 1;
    }
    strncpy(active_file, file_arg, sizeof(active_file) - 1);
    active_file[sizeof(active_file) - 1] = '\0';
  }

  if (eval_expr) {
    static char ebuf[256];
    snprintf(ebuf, sizeof(ebuf), "%s\n", eval_expr);
    ubasic_interactive = 0;
    ubasic_exec_immediate(ebuf);
    stream_close_all();
    return 0;
  }

  if (file_arg && !interactive_flag) {
    ubasic_interactive = 0;
    run_stored_program(0);
    stream_close_all();
    return 0;
  }

  repl_loop();
  stream_close_all();
  return 0;
}
