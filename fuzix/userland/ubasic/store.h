#ifndef __UBASIC_STORE_H__
#define __UBASIC_STORE_H__

#include <stddef.h>
#include <stdint.h>
#include "ubasic.h"

void store_init(void);
void store_clear(void);

/* Insert, replace, or (if body is empty/whitespace) delete line `num`.
   Returns 0 on success, -1 on out-of-memory. */
int store_set_line(line_t num, const char *body);

/* Delete all lines in inclusive range [first, last]. Returns count deleted. */
int store_delete_range(line_t first, line_t last);

/* Write lines in inclusive range [first, last] to fd. */
void store_list(line_t first, line_t last, int out_fd);

/* Load / save canonical program text from / to filesystem path.
   Returns 0 on success, -1 on I/O or memory error. */
int store_load(const char *path);
int store_save(const char *path);

/* O(log N) lookup returning pointer to "<num> <body>\n" in store_text(), or NULL. */
const char *store_find_line(line_t num);

const char *store_text(void);
size_t store_text_len(void);
size_t store_line_count(void);

#endif /* __UBASIC_STORE_H__ */
