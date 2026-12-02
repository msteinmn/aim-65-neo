#include <stdio.h>

int main(int argc, char *argv[]) {
  printf("argc=%d null_term=%d\n", argc, (argv[argc] == NULL) ? 1 : 0);
  for (int i = 0; i < argc; i++) {
    printf("argv[%d]=<%s>\n", i, argv[i]);
  }
  return 0;
}
