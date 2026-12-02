#include <stdint.h>
#include <aim65neo/sddos.h>

extern int _sd_readdir_raw(uint8_t *buf18);

int sd_readdir(sd_dirent_t *entry) {
  uint8_t raw[18];
  unsigned int nlen = 8;
  unsigned int elen = 3;
  unsigned int i, pos = 0;

  if (!entry) {
    return 0;
  }
  if (_sd_readdir_raw(raw) != 0) {
    return 0;
  }

  while (nlen > 0 && raw[nlen - 1] == ' ') {
    nlen--;
  }
  for (i = 0; i < nlen; i++) {
    entry->name[pos++] = (char)raw[i];
  }

  while (elen > 0 && raw[8 + elen - 1] == ' ') {
    elen--;
  }
  if (elen > 0) {
    entry->name[pos++] = '.';
    for (i = 0; i < elen; i++) {
      entry->name[pos++] = (char)raw[8 + i];
    }
  }
  entry->name[pos] = '\0';

  entry->attr = raw[11];
  entry->cluster = (uint16_t)raw[12] | ((uint16_t)raw[13] << 8);
  entry->size = (uint32_t)raw[14]
              | ((uint32_t)raw[15] << 8)
              | ((uint32_t)raw[16] << 16)
              | ((uint32_t)raw[17] << 24);
  return 1;
}
