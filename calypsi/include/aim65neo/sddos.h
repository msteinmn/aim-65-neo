#ifndef __AIM65NEO_SDDOS_H
#define __AIM65NEO_SDDOS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Non-interactive SD-DOS 8.3 file primitives (return 0 on success, -1 on error) */
void    sd_set_active_fd(uint8_t slot);
int     sd_open_in(const char *filename);
int     sd_open_out(const char *filename);
int     sd_open_append(const char *filename);
uint32_t sd_get_out_pos(void);
int     sd_read_byte(void);
size_t  sd_read_block(void *dst, size_t count);
size_t  sd_write_block(const void *src, size_t count);
int     _sd_seek_raw(unsigned char *buf5);     /* Returns 0..255 on success, or -1 on EOF */
int     sd_write_byte(uint8_t byte);
int     sd_close_in(void);
int     sd_close_out(void);
int     sd_unlink(const char *filename);
int     sd_rename(const char *oldname, const char *newname);
int     sd_total_clusters(void); /* Returns total data clusters, or -1 on error */
int     sd_mkdir(const char *path);
int     sd_rmdir(const char *path);
int     sd_chdir(const char *path);
int     sd_getcwd(char *buf, unsigned int size);

#define SD_ATTR_DIR 0x10u

typedef struct {
  char     name[13];   /* NUL-terminated "NAME.EXT" or "NAME" */
  uint8_t  attr;       /* FAT16 attribute byte (SD_ATTR_DIR = directory) */
  uint16_t cluster;    /* Starting cluster */
  uint32_t size;       /* File size in bytes */
} sd_dirent_t;

int     sd_opendir(const char *path);
int     sd_readdir(sd_dirent_t *entry); /* 1 = entry read, 0 = end of dir */
int     sd_closedir(void);

#ifdef __cplusplus
}
#endif

#endif /* __AIM65NEO_SDDOS_H */
