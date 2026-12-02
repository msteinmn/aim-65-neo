#include <stdio.h>
#include <aim65neo/sddos.h>

int main(int argc, char *argv[]) {
  const char *path = (argc > 1) ? argv[1] : "";
  sd_dirent_t ent;
  unsigned int count = 0;

  if (sd_opendir(path) != 0) {
    printf("OPENDIR FAILED: %s\n", path);
    return 1;
  }

  while (sd_readdir(&ent) > 0) {
    if (ent.attr & SD_ATTR_DIR) {
      printf("%-12s <DIR>  %u\n", ent.name, (unsigned int)ent.cluster);
    } else {
      printf("%-12s %lu B  %u\n", ent.name, (unsigned long)ent.size, (unsigned int)ent.cluster);
    }
    count++;
  }

  sd_closedir();
  printf("TOTAL=%u\n", count);
  return 0;
}
