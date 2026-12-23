#ifndef GOZ_OS_H
#define GOZ_OS_H

#include <stdint.h>
#include <stddef.h>

/* Mutually exclusive target selection */
#if defined(FUZIX_NEO)
#  define GOZ_TARGET_FUZIX 1
#elif defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
#  define GOZ_TARGET_SDDOS 1
#else
#  define GOZ_TARGET_HOST  1
#endif

#if defined(GOZ_TARGET_SDDOS)
#  include <aim65neo/sddos.h>
#  define goz_os_unlink(p)      sd_unlink(p)
#  define goz_os_rename(o, n)   sd_rename((o), (n))
#  define goz_os_mkdir(p)       sd_mkdir(p)
#  define goz_os_chdir(p)       sd_chdir(p)
#  define goz_os_getcwd(b, sz)  (sd_getcwd((b), (sz)) == 0)
#elif defined(GOZ_TARGET_FUZIX)
#  include <errno.h>
#  include <fcntl.h>
#  include <sys/stat.h>
#  include <unistd.h>
#  include <stdio.h>
#  define goz_os_unlink(p)      unlink(p)
#  define goz_os_rename(o, n)   rename((o), (n))
#  define goz_os_mkdir(p)       mkdir((p), 0755)
#  define goz_os_chdir(p)       chdir(p)
#  define goz_os_getcwd(b, sz)  (getcwd((b), (sz)) != NULL)
#else
#  include <sys/stat.h>
#  include <unistd.h>
#  include <stdio.h>
#  define goz_os_unlink(p)      remove(p)
#  define goz_os_rename(o, n)   rename((o), (n))
#  define goz_os_mkdir(p)       mkdir((p), 0755)
#  define goz_os_chdir(p)       chdir(p)
#  define goz_os_getcwd(b, sz)  (getcwd((b), (sz)) != NULL)
#endif

#endif /* GOZ_OS_H */
