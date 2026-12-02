#include <calypsi/stubs.h>
#include <stdio.h>

void _Stub_assert(const char *filename, int linenum) {
  printf("\nASSERTION FAILED: %s:%d\n", filename ? filename : "?", linenum);
  _Stub_exit(1);
}
