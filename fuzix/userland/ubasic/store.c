#include <ctype.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "store.h"

struct store_entry {
  line_t num;
  uint16_t offset;
};

#define STORE_MAX_TEXT 32760u

static char *text_buf = NULL;
static size_t text_len = 0;
static size_t text_cap = 0;

static struct store_entry *entries = NULL;
static size_t entry_count = 0;
static size_t entry_cap = 0;

static char empty_prog[1] = { '\0' };

static int ensure_text_cap(size_t needed)
{
  char *nb;
  size_t ncap;

  if (needed > STORE_MAX_TEXT)
    return -1;
  if (needed <= text_cap)
    return 0;
  ncap = text_cap ? text_cap : 1024u;
  while (ncap < needed) {
    ncap += (ncap < 4096u) ? ncap : 1024u;
    if (ncap > STORE_MAX_TEXT) {
      ncap = STORE_MAX_TEXT;
      break;
    }
  }
  nb = (char *)realloc(text_buf, ncap);
  if (!nb)
    return -1;
  text_buf = nb;
  text_cap = ncap;
  return 0;
}

static int ensure_entry_cap(size_t needed)
{
  struct store_entry *ne;
  size_t ncap;

  if (needed <= entry_cap)
    return 0;
  ncap = entry_cap ? (entry_cap + 64u) : 64u;
  while (ncap < needed)
    ncap += 64u;
  ne = (struct store_entry *)realloc(entries, ncap * sizeof(struct store_entry));
  if (!ne)
    return -1;
  entries = ne;
  entry_cap = ncap;
  return 0;
}

/* Binary search: returns index where `num` resides or should be inserted. */
static size_t find_slot(line_t num, int *found)
{
  size_t lo = 0, hi = entry_count;
  while (lo < hi) {
    size_t mid = lo + ((hi - lo) >> 1);
    if (entries[mid].num == num) {
      *found = 1;
      return mid;
    }
    if (entries[mid].num < num)
      lo = mid + 1;
    else
      hi = mid;
  }
  *found = 0;
  return lo;
}

void store_init(void)
{
  store_clear();
}

void store_clear(void)
{
  text_len = 0;
  entry_count = 0;
  if (text_buf)
    text_buf[0] = '\0';
  ubasic_invalidate_cont();
}

int store_set_line(line_t num, const char *body)
{
  char numbuf[8];
  const char *p = body;
  size_t body_len, num_len, new_len, idx, start, end, old_len, k;
  int found, has_nonspace = 0;
  int32_t delta;

  if (num == 0)
    return -1;

  /* Strip one optional space separating line number and statement text */
  if (*p == ' ' || *p == '\t')
    p++;

  body_len = strlen(p);
  while (body_len > 0 && (p[body_len - 1] == '\n' || p[body_len - 1] == '\r'))
    body_len--;

  for (k = 0; k < body_len; k++) {
    if (p[k] != ' ' && p[k] != '\t') {
      has_nonspace = 1;
      break;
    }
  }

  ubasic_invalidate_cont();
  idx = find_slot(num, &found);

  /* Empty body deletes the line if present */
  if (!has_nonspace) {
    if (!found)
      return 0;
    start = entries[idx].offset;
    end = (idx + 1 < entry_count) ? entries[idx + 1].offset : text_len;
    old_len = end - start;
    memmove(text_buf + start, text_buf + end, text_len - end + 1);
    text_len -= old_len;
    memmove(&entries[idx], &entries[idx + 1],
            (entry_count - idx - 1) * sizeof(struct store_entry));
    entry_count--;
    for (k = idx; k < entry_count; k++)
      entries[k].offset = (uint16_t)(entries[k].offset - old_len);
    return 0;
  }

  num_len = (size_t)snprintf(numbuf, sizeof(numbuf), "%u", (unsigned int)num);
  /* Canonical format: "<num> <body>\n" */
  new_len = num_len + 1 + body_len + 1;

  if (found) {
    start = entries[idx].offset;
    end = (idx + 1 < entry_count) ? entries[idx + 1].offset : text_len;
    old_len = end - start;
  } else {
    start = (idx < entry_count) ? entries[idx].offset : text_len;
    end = start;
    old_len = 0;
  }

  if (ensure_text_cap(text_len - old_len + new_len + 1) < 0)
    return -1;
  if (!found && ensure_entry_cap(entry_count + 1) < 0)
    return -1;

  memmove(text_buf + start + new_len, text_buf + end, text_len - end + 1);
  memcpy(text_buf + start, numbuf, num_len);
  text_buf[start + num_len] = ' ';
  memcpy(text_buf + start + num_len + 1, p, body_len);
  text_buf[start + num_len + 1 + body_len] = '\n';

  text_len = text_len - old_len + new_len;
  delta = (int32_t)new_len - (int32_t)old_len;

  if (!found) {
    memmove(&entries[idx + 1], &entries[idx],
            (entry_count - idx) * sizeof(struct store_entry));
    entries[idx].num = num;
    entries[idx].offset = (uint16_t)start;
    entry_count++;
  }
  for (k = idx + 1; k < entry_count; k++)
    entries[k].offset = (uint16_t)((int32_t)entries[k].offset + delta);

  return 0;
}

int store_delete_range(line_t first, line_t last)
{
  size_t i0, i1, start, end, del_bytes, del_lines, k;
  int dummy;

  if (first > last || entry_count == 0)
    return 0;

  i0 = find_slot(first, &dummy);
  i1 = i0;
  while (i1 < entry_count && entries[i1].num <= last)
    i1++;

  if (i0 >= i1)
    return 0;

  ubasic_invalidate_cont();
  start = entries[i0].offset;
  end = (i1 < entry_count) ? entries[i1].offset : text_len;
  del_bytes = end - start;
  del_lines = i1 - i0;

  memmove(text_buf + start, text_buf + end, text_len - end + 1);
  text_len -= del_bytes;

  memmove(&entries[i0], &entries[i1],
          (entry_count - i1) * sizeof(struct store_entry));
  entry_count -= del_lines;

  for (k = i0; k < entry_count; k++)
    entries[k].offset = (uint16_t)(entries[k].offset - del_bytes);

  return (int)del_lines;
}

void store_list(line_t first, line_t last, int out_fd)
{
  size_t i;
  int dummy;

  if (first > last || entry_count == 0)
    return;

  for (i = find_slot(first, &dummy); i < entry_count && entries[i].num <= last; i++) {
    size_t start = entries[i].offset;
    size_t end = (i + 1 < entry_count) ? entries[i + 1].offset : text_len;
    if (ubasic_brk_flag) {
      ubasic_brk_flag = 0;
      write(2, "\nBREAK\n", 7);
      break;
    }
    write(out_fd, text_buf + start, end - start);
  }
}

static int parse_and_store_file_line(const char *line, int is_first_line)
{
  const char *p = line;
  unsigned long num = 0;

  while (*p == ' ' || *p == '\t')
    p++;
  if (*p == '\0' || *p == '\r' || *p == '\n')
    return 0;
  if (is_first_line && p[0] == '#' && p[1] == '!')
    return 0;
  if (!isdigit((unsigned char)*p))
    return -1;
  while (isdigit((unsigned char)*p)) {
    num = num * 10ul + (unsigned long)(*p - '0');
    if (num > 65534ul)
      return -1;
    p++;
  }
  if (num == 0)
    return -1;
  return store_set_line((line_t)num, p);
}

int store_load(const char *path)
{
  static char rdbuf[256];
  static char lnbuf[256];
  int fd, n, i, lpos = 0, first_line = 1;

  fd = open(path, O_RDONLY);
  if (fd < 0)
    return -1;

  store_clear();
  while ((n = (int)read(fd, rdbuf, sizeof(rdbuf))) > 0) {
    for (i = 0; i < n; i++) {
      char c = rdbuf[i];
      if (c == '\r')
        continue;
      if (c == '\n') {
        lnbuf[lpos] = '\0';
        if (parse_and_store_file_line(lnbuf, first_line) < 0) {
          close(fd);
          return -1;
        }
        first_line = 0;
        lpos = 0;
      } else if (lpos < (int)sizeof(lnbuf) - 1) {
        lnbuf[lpos++] = c;
      }
    }
  }
  if (n < 0) {
    close(fd);
    return -1;
  }
  if (lpos > 0) {
    lnbuf[lpos] = '\0';
    if (parse_and_store_file_line(lnbuf, first_line) < 0) {
      close(fd);
      return -1;
    }
  }
  close(fd);
  return 0;
}

int store_save(const char *path)
{
  int fd;
  size_t off = 0;

  fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
  if (fd < 0)
    return -1;

  while (off < text_len) {
    size_t chunk = text_len - off;
    int w;
    if (chunk > 512u)
      chunk = 512u;
    w = (int)write(fd, text_buf + off, chunk);
    if (w <= 0) {
      close(fd);
      return -1;
    }
    off += (size_t)w;
  }
  close(fd);
  return 0;
}

const char *store_find_line(line_t num)
{
  int found = 0;
  size_t idx;

  if (!text_buf || entry_count == 0)
    return NULL;
  idx = find_slot(num, &found);
  if (!found)
    return NULL;
  return text_buf + entries[idx].offset;
}

const char *store_text(void)
{
  return (text_buf && text_len > 0) ? text_buf : empty_prog;
}

size_t store_text_len(void)
{
  return text_len;
}

size_t store_line_count(void)
{
  return entry_count;
}
