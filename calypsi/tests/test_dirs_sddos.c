#include <stdio.h>
#include <string.h>
#include <aim65neo.h>

int main(void) {
  char cwd[64], buf[32];
  size_t n;
  memset(cwd, 0x5A, sizeof(cwd));
  int rc_icwd = sd_getcwd(cwd, sizeof(cwd));
  printf("INIT_CWD=%d:%s\n", rc_icwd, cwd);

  int rc_mk1 = sd_mkdir("CDIR");
  int rc_mk2 = sd_mkdir("/CDIR/NEST");
  int dup_rej = (sd_mkdir("CDIR") != 0);
  printf("MKDIR=%d,%d DUP_REJECT=%d\n", rc_mk1, rc_mk2, dup_rej);

  int rc_cd = sd_chdir("CDIR/NEST");
  int rc_cwd = sd_getcwd(cwd, sizeof(cwd));
  printf("CHDIR_NEST=%d CWD=%d:%s\n", rc_cd, rc_cwd, cwd);

  FILE *fp = fopen("LOCAL.TXT", "w");
  if (!fp) { printf("ERR_OPEN_LOCAL\n"); return 1; }
  fputs("Dir API OK", fp);
  fclose(fp);

  int rc_up = sd_chdir("..");
  sd_getcwd(cwd, sizeof(cwd));
  memset(buf, 0, sizeof(buf)); n = 0;
  fp = fopen("NEST/LOCAL.TXT", "r");
  if (fp) { n = fread(buf, 1, sizeof(buf) - 1, fp); buf[n] = 0; fclose(fp); }
  int ne_rej = (sd_rmdir("NEST") != 0);
  printf("UP=%d:%s READ=%s NONEMPTY_REJECT=%d\n", rc_up, cwd, buf, ne_rej);

  int rc_u = sd_unlink("NEST/LOCAL.TXT");
  int rc_rn = sd_rmdir("NEST");
  int rc_cr = sd_chdir("/");
  sd_getcwd(cwd, sizeof(cwd));
  int rc_rmc = sd_rmdir("/CDIR");
  int gone = (sd_chdir("/CDIR") != 0);
  printf("CLEANUP=%d,%d,%d ROOT=%s RM_CDIR=%d GONE=%d\n", rc_u, rc_rn, rc_cr, cwd, rc_rmc, gone);
  return 0;
}
