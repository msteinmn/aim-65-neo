/* Fuzix configuration for AIM-65 NEO (W65C816S) */

#undef CONFIG_IDUMP
#undef CONFIG_MONITOR
#undef CONFIG_PROFIL
#undef CONFIG_ACCT

#define CONFIG_MULTI
#define CONFIG_BANKS        1
#define CONFIG_CALL_R2L

#undef CONFIG_NET
#undef CONFIG_NET_NATIVE
#undef CONFIG_VT

#define CONFIG_BANK_65C816
#define CONFIG_CUSTOM_VALADDR
#define KERNEL_BANK         0
#define MAX_MAPS            31
#define PTABSIZE            31
#define MAP_SIZE            0xF000
#define STACK_BANKOFF       0x04

#define CONFIG_LARGE_IO_DIRECT(x) 1

#define TICKSPERSEC         100
#define MAPBASE             0x0000
#define PROGBASE            0x0700
#define PROGLOAD            0x1000
#define PROGTOP             0xF000

#define BOOT_TTY            513
#define CMDLINE             NULL

#define NUM_DEV_TTY         5
#define TTYDEV              BOOT_TTY
#define NBUFS               48
#define NMOUNTS             4
#define OFTSIZE             64
#define ITABSIZE            48

/* Hardware DS3231M RTC via DUART Ch B -> SC18IM704 I2C bridge */
#define CONFIG_RTC
#define CONFIG_RTC_FULL
#define CONFIG_RTC_INTERVAL 100

#define plt_discard()
#define plt_copyright()

#define BOOTDEVICENAMES     "hd#"

/* SD Card / Block Device support */
#define CONFIG_SD
#define SD_DRIVE_COUNT 1
#define CONFIG_BLKDEV
#define MAX_BLKDEV 1
#define BLKDEV_COUNT 1
#define CONFIG_MULTI_IDE 0
