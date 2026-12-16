// AIM-65 NEO FUZIX implementation for upstream extmod/modmachine.c
// Included via #define MICROPY_PY_MACHINE_INCLUDEFILE "modmachine_fuzix.c"

#include <stdint.h>
#include <stdbool.h>
#include "py/runtime.h"
#include "py/mphal.h"
#include "py/mperrno.h"
#include "extmod/modmachine.h"

#ifndef NO_QSTR
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/rtc.h>
#endif

struct fuzix_mb_info_m {
    uint16_t magic;
    uint8_t  total_banks;
    uint8_t  code_banks;
    uint8_t  ram_banks;
    uint8_t  flags;
    uint16_t reloc_cached;
    uint8_t  phys_bank[16];
    uint8_t  pad[4];
};

extern uint8_t fuzix_get_base_bank(void);
extern volatile uint8_t fuzix_mp_sigint_pending;
extern void fuzix_mp_handle_sigint(void);

// Nominal PHI2 frequency (Hz). Default 4 MHz; user-adjustable via machine.freq(hz).
static uint32_t fuzix_nominal_freq_hz = 4000000UL;

static bool fuzix_bank_is_owned(uint8_t bank) {
    #ifndef NO_QSTR
    uint8_t base = fuzix_get_base_bank();
    if (bank == base) {
        return true;
    }
    const struct fuzix_mb_info_m *mb =
        (const struct fuzix_mb_info_m *)(((uintptr_t)base << 16) | 0x0000UL);
    if (mb->magic == 0x424DU) {
        uint8_t n = mb->total_banks <= 16U ? mb->total_banks : 16U;
        for (uint8_t i = 0; i < n; i++) {
            if (mb->phys_bank[i] == bank) {
                return true;
            }
        }
    }
    return false;
    #else
    (void)bank;
    return true;
    #endif
}

static bool fuzix_is_safe_via_gpio_reg(uint32_t addr, uint align) {
    // Only allow 1-byte access to VIA Port A/B data and DDR registers:
    // $00:A800 (DRB), $00:A802 (DDRB), $00:A803 (DDRA), $00:A80F (DRA no-handshake)
    if (align != 1U) {
        return false;
    }
    return (addr == 0x00A800UL) || (addr == 0x00A802UL) ||
           (addr == 0x00A803UL) || (addr == 0x00A80FUL);
}

// -----------------------------------------------------------------------------
// FUZIX-safe mem8 / mem16 / mem32 address validation
// -----------------------------------------------------------------------------
static uintptr_t fuzix_mem_validate_addr(mp_obj_t addr_o, uint align, bool is_write) {
    mp_int_t addr_s = mp_obj_get_int(addr_o);
    if (addr_s < 0 || (uint32_t)addr_s > 0x00FFFFFFUL) {
        mp_raise_ValueError(MP_ERROR_TEXT("address out of 24-bit range"));
    }
    uint32_t addr = (uint32_t)addr_s;
    if (((addr & 0xFFFFUL) + (uint32_t)align) > 0x10000UL) {
        mp_raise_ValueError(MP_ERROR_TEXT("access crosses 64KB bank boundary"));
    }
    uint8_t bank = (uint8_t)(addr >> 16);

    if (is_write) {
        if (bank >= 0x20U && bank <= 0x27U) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: Flash ROM ($20:0000-$27FFFF)"));
        }
        if (bank == 0x00U) {
            if (fuzix_is_safe_via_gpio_reg(addr, align)) {
                #ifndef NO_QSTR
                if (geteuid() != 0) {
                    mp_raise_OSError(MP_EPERM);
                }
                #endif
                return (uintptr_t)addr;
            }
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: FUZIX kernel / protected Bank $00"));
        }
        if (!fuzix_bank_is_owned(bank)) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: RAM bank not owned by process"));
        }
        #ifndef NO_QSTR
        if (bank == fuzix_get_base_bank() && (addr & 0xFFFFUL) < 0x1000UL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: process header / stack ($0000-$0FFF)"));
        }
        #endif
    } else {
        // Reads: own process banks and Flash ROM ($20-$27) are always readable;
        // Bank $00 or other physical banks require root.
        bool is_rom = (bank >= 0x20U && bank <= 0x27U);
        if (!is_rom && !fuzix_bank_is_owned(bank)) {
            #ifndef NO_QSTR
            if (geteuid() != 0) {
                mp_raise_OSError(MP_EPERM);
            }
            #endif
        }
    }
    return (uintptr_t)addr;
}

uintptr_t fuzix_mem_get_read_addr(mp_obj_t addr_o, uint align) {
    return fuzix_mem_validate_addr(addr_o, align, false);
}

uintptr_t fuzix_mem_get_write_addr(mp_obj_t addr_o, uint align) {
    return fuzix_mem_validate_addr(addr_o, align, true);
}

// -----------------------------------------------------------------------------
// Core machine callbacks required by extmod/modmachine.c
// -----------------------------------------------------------------------------
static void mp_machine_idle(void) {
    if (fuzix_mp_sigint_pending) {
        fuzix_mp_handle_sigint();
    }
    mp_hal_delay_ms(1);
}

MP_NORETURN static void mp_machine_reset(void) {
    // Safe userland exit — never hard-reboots the FUZIX kernel.
    mp_raise_type(&mp_type_SystemExit);
}

static mp_int_t mp_machine_reset_cause(void) {
    return 0;
}

// -----------------------------------------------------------------------------
// machine.freq([hz]) & machine.unique_id()
// -----------------------------------------------------------------------------
static mp_obj_t fuzix_machine_freq(size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        return mp_obj_new_int_from_uint(fuzix_nominal_freq_hz);
    }
    mp_int_t hz = mp_obj_get_int(args[0]);
    if (hz <= 0 || hz > 16000000L) {
        mp_raise_ValueError(MP_ERROR_TEXT("invalid frequency"));
    }
    fuzix_nominal_freq_hz = (uint32_t)hz;
    return mp_const_none;
}
MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(fuzix_machine_freq_obj, 0, 1, fuzix_machine_freq);

static mp_obj_t fuzix_machine_unique_id(void) {
    static const uint8_t id[8] = { 'A', 'I', 'M', '6', '5', 'N', 'E', 'O' };
    return mp_obj_new_bytes(id, sizeof(id));
}
MP_DEFINE_CONST_FUN_OBJ_0(fuzix_machine_unique_id_obj, fuzix_machine_unique_id);

// -----------------------------------------------------------------------------
// machine.RTC backed by FUZIX /dev/rtc (struct cmos_rtc, CMOS_RTC_BCD)
// -----------------------------------------------------------------------------
typedef struct _machine_rtc_obj_t {
    mp_obj_base_t base;
} machine_rtc_obj_t;

static const machine_rtc_obj_t MICROPY_OBJ_BASE_ALIGNMENT machine_rtc_obj = { { &machine_rtc_type } };

#ifndef NO_QSTR
static uint8_t rtc_bcd2bin(uint8_t b) {
    return (uint8_t)(((b >> 4) * 10U) + (b & 0x0FU));
}

static uint8_t rtc_bin2bcd(uint8_t v) {
    return (uint8_t)(((v / 10U) << 4) | (v % 10U));
}

// MicroPython weekday: 0=Monday .. 6=Sunday (Sakamoto's algorithm)
static uint8_t rtc_weekday(int y, int m, int d) {
    static const uint8_t t[12] = { 0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4 };
    if (m < 3) {
        y -= 1;
    }
    int sun0 = (y + y / 4 - y / 100 + y / 400 + t[m - 1] + d) % 7;
    return (uint8_t)((sun0 + 6) % 7);
}
#endif

static mp_obj_t machine_rtc_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    (void)type;
    (void)args;
    mp_arg_check_num(n_args, n_kw, 0, 0, false);
    return MP_OBJ_FROM_PTR(&machine_rtc_obj);
}

static mp_obj_t machine_rtc_datetime(size_t n_args, const mp_obj_t *args) {
    #ifndef NO_QSTR
    if (n_args == 1) {
        struct cmos_rtc cmos;
        int fd = open("/dev/rtc", O_RDONLY);
        if (fd < 0) {
            mp_raise_OSError(errno);
        }
        int n = read(fd, &cmos, sizeof(cmos));
        int saved_errno = errno;
        close(fd);
        if (n < (int)sizeof(cmos)) {
            mp_raise_OSError(n < 0 ? saved_errno : MP_EIO);
        }
        if (cmos.type != CMOS_RTC_BCD) {
            mp_raise_OSError(MP_EIO);
        }
        int year = (int)rtc_bcd2bin(cmos.data.bytes[0]) * 100 + (int)rtc_bcd2bin(cmos.data.bytes[1]);
        // FUZIX cmos_rtc stores month as 0..11 BCD; MicroPython expects 1..12
        int month = (int)rtc_bcd2bin(cmos.data.bytes[2]) + 1;
        int day = (int)rtc_bcd2bin(cmos.data.bytes[3]);
        int hour = (int)rtc_bcd2bin(cmos.data.bytes[4]);
        int minute = (int)rtc_bcd2bin(cmos.data.bytes[5]);
        int second = (int)rtc_bcd2bin(cmos.data.bytes[6]);
        int wday = (int)rtc_weekday(year, month, day);

        mp_obj_t tuple[8] = {
            MP_OBJ_NEW_SMALL_INT(year),
            MP_OBJ_NEW_SMALL_INT(month),
            MP_OBJ_NEW_SMALL_INT(day),
            MP_OBJ_NEW_SMALL_INT(wday),
            MP_OBJ_NEW_SMALL_INT(hour),
            MP_OBJ_NEW_SMALL_INT(minute),
            MP_OBJ_NEW_SMALL_INT(second),
            MP_OBJ_NEW_SMALL_INT(0),
        };
        return mp_obj_new_tuple(8, tuple);
    } else {
        mp_obj_t *items;
        mp_obj_get_array_fixed_n(args[1], 8, &items);
        mp_int_t year = mp_obj_get_int(items[0]);
        mp_int_t month = mp_obj_get_int(items[1]);
        mp_int_t day = mp_obj_get_int(items[2]);
        mp_int_t hour = mp_obj_get_int(items[4]);
        mp_int_t minute = mp_obj_get_int(items[5]);
        mp_int_t second = mp_obj_get_int(items[6]);
        if (year < 2000 || year > 2099 || month < 1 || month > 12 ||
            day < 1 || day > 31 || hour < 0 || hour > 23 ||
            minute < 0 || minute > 59 || second < 0 || second > 59) {
            mp_raise_ValueError(MP_ERROR_TEXT("invalid datetime"));
        }
        struct cmos_rtc cmos;
        cmos.type = CMOS_RTC_BCD;
        cmos.data.bytes[0] = rtc_bin2bcd((uint8_t)(year / 100));
        cmos.data.bytes[1] = rtc_bin2bcd((uint8_t)(year % 100));
        cmos.data.bytes[2] = rtc_bin2bcd((uint8_t)(month - 1));
        cmos.data.bytes[3] = rtc_bin2bcd((uint8_t)day);
        cmos.data.bytes[4] = rtc_bin2bcd((uint8_t)hour);
        cmos.data.bytes[5] = rtc_bin2bcd((uint8_t)minute);
        cmos.data.bytes[6] = rtc_bin2bcd((uint8_t)second);
        cmos.data.bytes[7] = 0U;

        int fd = open("/dev/rtc", O_WRONLY);
        if (fd < 0) {
            mp_raise_OSError(errno);
        }
        int n = write(fd, &cmos, sizeof(cmos));
        int saved_errno = errno;
        close(fd);
        if (n != (int)sizeof(cmos)) {
            mp_raise_OSError(n < 0 ? saved_errno : MP_EIO);
        }
        return mp_const_none;
    }
    #else
    (void)n_args;
    (void)args;
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_rtc_datetime_obj, 1, 2, machine_rtc_datetime);

static const mp_rom_map_elem_t machine_rtc_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_datetime), MP_ROM_PTR(&machine_rtc_datetime_obj) },
};
static MP_DEFINE_CONST_DICT(machine_rtc_locals_dict, machine_rtc_locals_dict_table);

MP_DEFINE_CONST_OBJ_TYPE(
    machine_rtc_type,
    MP_QSTR_RTC,
    MP_TYPE_FLAG_NONE,
    make_new, machine_rtc_make_new,
    locals_dict, &machine_rtc_locals_dict
);
