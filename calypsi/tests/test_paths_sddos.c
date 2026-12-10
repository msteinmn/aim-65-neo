#include <stdio.h>
#include <string.h>
#include <aim65neo.h>

int main(void) {
  char buf[32];
  size_t n;

  /* 1. Create a file inside a nested subdirectory */
  FILE *fp = fopen("/DIR1/SUB/HELLO.TXT", "w");
  if (!fp) {
    printf("ERR_CREATE_NESTED\n");
    return 1;
  }
  fputs("Nested Path OK", fp);
  fclose(fp);

  /* 2. Read back using a relative path with ".." traversal */
  memset(buf, 0, sizeof(buf));
  n = 0;
  fp = fopen("DIR1/SUB/../SUB/HELLO.TXT", "r");
  if (fp) {
    n = fread(buf, 1, sizeof(buf) - 1, fp);
    buf[n] = '\0';
    fclose(fp);
  }
  printf("DOTDOT_READ=%s\n", buf);

  /* 3. Cross-directory sd_rename from /DIR1/SUB to /DIR2 */
  int rc_ren = sd_rename("/DIR1/SUB/HELLO.TXT", "/DIR2/MOVED.TXT");
  FILE *old_fp = fopen("/DIR1/SUB/HELLO.TXT", "r");
  int old_gone = (old_fp == NULL) ? 1 : 0;
  if (old_fp) fclose(old_fp);

  memset(buf, 0, sizeof(buf));
  n = 0;
  FILE *new_fp = fopen("/DIR2/MOVED.TXT", "r");
  if (new_fp) {
    n = fread(buf, 1, sizeof(buf) - 1, new_fp);
    buf[n] = '\0';
    fclose(new_fp);
  }
  printf("XDIR_RENAME=%d OLD_GONE=%d READ=%s\n", rc_ren, old_gone, buf);

  /* 4. Unlink /DIR2/MOVED.TXT and verify it is gone */
  int rc_unl = sd_unlink("/DIR2/MOVED.TXT");
  FILE *chk_fp = fopen("/DIR2/MOVED.TXT", "r");
  int gone = (chk_fp == NULL) ? 1 : 0;
  if (chk_fp) fclose(chk_fp);
  printf("UNLINK=%d GONE=%d\n", rc_unl, gone);

  /* 5. Reject creation inside a nonexistent parent directory */
  FILE *bad_fp = fopen("/NO_SUCH/FILE.TXT", "w");
  int bad_rej = (bad_fp == NULL) ? 1 : 0;
  if (bad_fp) fclose(bad_fp);
  printf("BAD_DIR_REJECT=%d\n", bad_rej);

  return 0;
}
