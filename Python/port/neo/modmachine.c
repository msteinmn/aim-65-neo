/*
 * MicroPython machine module for AIM-65 NEO
 * Extends extmod/modmachine.c with port-specific hooks and NEO features
 */

#include "py/runtime.h"
#include "py/mphal.h"
#include "py/obj.h"
#include "py/objstr.h"
#include "extmod/modmachine.h"

#include <aim65neo/monitor.h>
#include <aim65neo/via.h>
#include <stdlib.h>

// Forward declarations from neo_time.c
extern void neo_time_poll(void);
extern uint32_t neo_time_ms(void);
extern uint32_t neo_time_cycles(void);
extern void neo_tick_init(void);
extern void neo_tick_deinit(void);

// ============================================================================
// Hardware Register Definitions (shadow copies for write-only registers)
// ============================================================================

#define NEO_CPLD_SHADOW   (*(volatile uint8_t __far *)0x00A482UL)  // Shadow of CONFIG_REG_2
#define NEO_CFG1_SHADOW   (*(volatile uint8_t __far *)0x00A483UL)  // Shadow of CONFIG_REG_1

// CONFIG_REG_2 bit masks
#define NEO_BIT_FLASH_EN  0x01  // Flash write enable (monitor-managed)
#define NEO_BIT_STEP_EN   0x02  // Single-step NMI enable
#define NEO_BIT_BRK_EN    0x04  // Hardware BRK trap enable
#define NEO_BIT_SLOW_EN   0x08  // Slow clock (1Hz) enable

// ============================================================================
// Memory Access (machine.mem8, machine.mem16)
// ============================================================================

#if MICROPY_NEO_MEM_GUARD
static bool neo_mem_check_write(uint32_t addr) {
    // Bank $00: monitor ZP, stack, I/O, vectors
    if ((addr & 0xFF0000) == 0x000000) {
        if (addr < 0x0100) return false;           // ZP
        if (addr < 0x0200) return false;           // Stack
        if (addr >= 0xA000 && addr <= 0xAFFF) return false;  // I/O
        if (addr >= 0xE000) return false;          // Monitor ROM shadow
    }
    // Bank $1F: SD-DOS BSS
    if ((addr & 0xFF0000) == 0x1F0000) return false;
    return true;
}
#endif

#define NEO_REG8(addr)  (*(volatile uint8_t __far *)(uint32_t)(addr))
#define NEO_REG16(addr) (*(volatile uint16_t __far *)(uint32_t)(addr))

STATIC mp_obj_t neo_mem_subscr(mp_obj_t self_in, mp_obj_t index_in, mp_obj_t value) {
    machine_mem_obj_t *self = MP_OBJ_TO_PTR(self_in);
    uint32_t addr = (uint32_t)mp_obj_get_int(index_in);

    // Validate 24-bit address
    if (addr > 0xFFFFFFUL) {
        mp_raise_ValueError(MP_ERROR_TEXT("address exceeds 24 bits"));
    }
    if (self->elem_size == 2 && (addr & 0xFFFF) == 0xFFFF) {
        // 16-bit access at $FFFF wraps within the bank on 65C816
        mp_raise_ValueError(MP_ERROR_TEXT("16-bit access crosses bank boundary"));
    }

    if (value == MP_OBJ_SENTINEL) {
        // Read
        if (self->elem_size == 1) {
            return mp_obj_new_int(NEO_REG8(addr));
        } else {
            return mp_obj_new_int(NEO_REG16(addr));
        }
    }

    if (value == MP_OBJ_NULL) {
        mp_raise_ValueError(MP_ERROR_TEXT("cannot delete memory"));
    }

    // Write
#if MICROPY_NEO_MEM_GUARD
    if (!neo_mem_check_write(addr)) {
        mp_raise_ValueError(MP_ERROR_TEXT("write to protected region"));
    }
#endif

    unsigned v = (unsigned)mp_obj_get_int(value);
    if (self->elem_size == 1) {
        NEO_REG8(addr) = (uint8_t)v;
    } else {
        NEO_REG16(addr) = (uint16_t)v;
    }
    return mp_const_none;
}

MP_DEFINE_CONST_OBJ_TYPE(
    machine_mem_type,
    MP_QSTR_mem,
    MP_TYPE_FLAG_NONE,
    subscr, neo_mem_subscr
);

const machine_mem_obj_t machine_mem8_obj = {
    .base = { &machine_mem_type },
    .elem_size = 1
};

const machine_mem_obj_t machine_mem16_obj = {
    .base = { &machine_mem_type },
    .elem_size = 2
};

#if MICROPY_PY_MACHINE_MEM32
const machine_mem_obj_t machine_mem32_obj = {
    .base = { &machine_mem_type },
    .elem_size = 4
};
#endif

// ============================================================================
// Required Port Functions (called by extmod/modmachine.c)
// ============================================================================

void mp_machine_idle(void) {
    // Yield to timebase poll
    neo_time_poll();
}

#if MICROPY_PY_MACHINE_RESET
MP_NORETURN void mp_machine_reset(void) {
    // Soft reset: re-initialize the VM
    // For a PGZ app, we cannot do a hardware reset without abandoning SD-DOS state
    mp_raise_msg(&mp_type_SystemExit, MP_ERROR_TEXT("soft reset"));
}

mp_int_t mp_machine_reset_cause(void) {
    // TODO: read from monitor's reset-cause variable if available
    return 0;
}
#endif

// ============================================================================
// NEO-Specific Functions
// ============================================================================

// machine.cycles() - raw PHI2 cycle counter (wraps at 2^32)
STATIC mp_obj_t machine_neo_cycles(void) {
    return mp_obj_new_int(neo_time_cycles());
}
STATIC MP_DEFINE_CONST_FUN_OBJ_0(machine_neo_cycles_obj, machine_neo_cycles);

// machine.slow_mode([enable]) - get/set slow clock mode (~1 Hz)
STATIC mp_obj_t machine_neo_slow_mode(size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        // Return current state from shadow
        bool enabled = (NEO_CPLD_SHADOW & NEO_BIT_SLOW_EN) != 0;
        return mp_obj_new_bool(enabled);
    }
    // Set state via shadow read-modify-write
    bool enable = mp_obj_is_true(args[0]);
    uint8_t val = NEO_CPLD_SHADOW & ~NEO_BIT_SLOW_EN;
    if (enable) {
        val |= NEO_BIT_SLOW_EN;
    }
    NEO_CONFIG_REG_2 = val;      // Write to hardware
    NEO_CPLD_SHADOW = val;       // Update shadow
    return mp_const_none;
}
STATIC MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_neo_slow_mode_obj, 0, 1, machine_neo_slow_mode);

// machine.step_mode([enable]) - get/set single-step NMI
STATIC mp_obj_t machine_neo_step_mode(size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        bool enabled = (NEO_CPLD_SHADOW & NEO_BIT_STEP_EN) != 0;
        return mp_obj_new_bool(enabled);
    }
    bool enable = mp_obj_is_true(args[0]);
    uint8_t val = NEO_CPLD_SHADOW & ~NEO_BIT_STEP_EN;
    if (enable) {
        val |= NEO_BIT_STEP_EN;
    }
    NEO_CONFIG_REG_2 = val;
    NEO_CPLD_SHADOW = val;
    return mp_const_none;
}
STATIC MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_neo_step_mode_obj, 0, 1, machine_neo_step_mode);

// machine.brk_trap([enable]) - get/set hardware BRK trap
STATIC mp_obj_t machine_neo_brk_trap(size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        bool enabled = (NEO_CPLD_SHADOW & NEO_BIT_BRK_EN) != 0;
        return mp_obj_new_bool(enabled);
    }
    bool enable = mp_obj_is_true(args[0]);
    uint8_t val = NEO_CPLD_SHADOW & ~NEO_BIT_BRK_EN;
    if (enable) {
        val |= NEO_BIT_BRK_EN;
    }
    NEO_CONFIG_REG_2 = val;
    NEO_CPLD_SHADOW = val;
    return mp_const_none;
}
STATIC MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_neo_brk_trap_obj, 0, 1, machine_neo_brk_trap);

// machine.monitor() - drop to monitor prompt (one-way, no return)
STATIC mp_obj_t machine_neo_monitor(void) {
    // This abandons the MicroPython application and SD-DOS loader state
    neo_warm_start();
    // Should not reach here
    return mp_const_none;
}
STATIC MP_DEFINE_CONST_FUN_OBJ_0(machine_neo_monitor_obj, machine_neo_monitor);

// machine.exit([code]) - clean exit to SD-DOS via RTL
STATIC mp_obj_t machine_neo_exit(size_t n_args, const mp_obj_t *args) {
    int code = 0;
    if (n_args > 0) {
        code = mp_obj_get_int(args[0]);
    }
    if (code < 0 || code > 255) {
        mp_raise_ValueError(MP_ERROR_TEXT("exit code must be 0-255"));
    }

    // Teardown: disable tick timer
    neo_tick_deinit();

    // Exit to SD-DOS (C runtime will RTL with exit code in A)
    exit(code);

    return mp_const_none; // not reached
}
STATIC MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_neo_exit_obj, 0, 1, machine_neo_exit);

// machine.flash_burn(src, dst, len) - program SST39VF040 flash
STATIC mp_obj_t machine_neo_flash_burn(mp_obj_t src_obj, mp_obj_t dst_obj, mp_obj_t len_obj) {
    uint32_t src = (uint32_t)mp_obj_get_int(src_obj);
    uint32_t dst = (uint32_t)mp_obj_get_int(dst_obj);
    uint32_t len = (uint32_t)mp_obj_get_int(len_obj);

    // Validate destination is in flash range ($20:0000-$27:FFFF)
    if (dst < 0x200000 || dst > 0x27FFFF) {
        mp_raise_ValueError(MP_ERROR_TEXT("destination must be in flash $20:0000-$27:FFFF"));
    }

    if (len == 0) {
        return mp_const_none; // no-op
    }

    // TODO: Implement flash burn via monitor's CALYPSI_FLASH_BURN ($00FFE0)
    // This requires:
    // 1. Building SD_CMD_BUF with 12-byte parameter block
    // 2. Calling the far API vector
    // 3. Handling errors (ticks lost during SEI, etc.)

    mp_raise_NotImplementedError(MP_ERROR_TEXT("flash_burn not yet implemented"));

    return mp_const_none;
}
STATIC MP_DEFINE_CONST_FUN_OBJ_3(machine_neo_flash_burn_obj, machine_neo_flash_burn);

// machine.display_write(text) - write up to 80 chars to display buffer
STATIC mp_obj_t machine_neo_display_write(mp_obj_t text_obj) {
    size_t len;
    const char *text = mp_obj_str_get_data(text_obj, &len);

    volatile uint8_t __far *dibuff = (volatile uint8_t __far *)0x00A438UL;

    // Copy text, truncate at 80 chars
    size_t i;
    for (i = 0; i < 80 && i < len; i++) {
        dibuff[i] = (uint8_t)text[i];
    }

    // Pad remainder with spaces
    for (; i < 80; i++) {
        dibuff[i] = ' ';
    }

    return mp_const_none;
}
STATIC MP_DEFINE_CONST_FUN_OBJ_1(machine_neo_display_write_obj, machine_neo_display_write);

// machine.display_read() - read 80-char display buffer
STATIC mp_obj_t machine_neo_display_read(void) {
    volatile uint8_t __far *dibuff = (volatile uint8_t __far *)0x00A438UL;

    char buf[81];
    for (int i = 0; i < 80; i++) {
        buf[i] = (char)dibuff[i];
    }
    buf[80] = '\0';

    return mp_obj_new_str(buf, 80);
}
STATIC MP_DEFINE_CONST_FUN_OBJ_0(machine_neo_display_read_obj, machine_neo_display_read);

// machine.key_read() - read keyboard scancode (returns None if empty)
STATIC mp_obj_t machine_neo_key_read(void) {
    uint8_t scancode = NEO_KBD_READ;

    if (scancode == 0xFF) {
        return mp_const_none; // buffer empty
    }

    return mp_obj_new_int(scancode);
}
STATIC MP_DEFINE_CONST_FUN_OBJ_0(machine_neo_key_read_obj, machine_neo_key_read);

// machine.sys_info() - return hardware information dict
STATIC mp_obj_t machine_neo_sys_info(void) {
    mp_obj_dict_t *dict = mp_obj_new_dict(2);

    // RAM banks (32 = 2 MB)
    mp_obj_dict_store(
        MP_OBJ_FROM_PTR(dict),
        MP_OBJ_NEW_QSTR(MP_QSTR_ram_banks),
        mp_obj_new_int(32)
    );

    // ROM revision (from CALYPSI_SYS_INFO)
    // TODO: actually call CALYPSI_SYS_INFO to get real value
    mp_obj_dict_store(
        MP_OBJ_FROM_PTR(dict),
        MP_OBJ_NEW_QSTR(MP_QSTR_rom_rev),
        mp_obj_new_int(0x0B01)
    );

    return MP_OBJ_FROM_PTR(dict);
}
STATIC MP_DEFINE_CONST_FUN_OBJ_0(machine_neo_sys_info_obj, machine_neo_sys_info);

// ============================================================================
// Module Globals Table (added to machine module via MICROPY_PY_MACHINE_EXTRA_GLOBALS)
// ============================================================================

STATIC const mp_rom_map_elem_t machine_neo_globals_table[] = {
    // NEO-specific functions
    { MP_ROM_QSTR(MP_QSTR_cycles), MP_ROM_PTR(&machine_neo_cycles_obj) },
    { MP_ROM_QSTR(MP_QSTR_slow_mode), MP_ROM_PTR(&machine_neo_slow_mode_obj) },
    { MP_ROM_QSTR(MP_QSTR_step_mode), MP_ROM_PTR(&machine_neo_step_mode_obj) },
    { MP_ROM_QSTR(MP_QSTR_brk_trap), MP_ROM_PTR(&machine_neo_brk_trap_obj) },
    { MP_ROM_QSTR(MP_QSTR_monitor), MP_ROM_PTR(&machine_neo_monitor_obj) },
    { MP_ROM_QSTR(MP_QSTR_exit), MP_ROM_PTR(&machine_neo_exit_obj) },
    { MP_ROM_QSTR(MP_QSTR_flash_burn), MP_ROM_PTR(&machine_neo_flash_burn_obj) },
    { MP_ROM_QSTR(MP_QSTR_display_write), MP_ROM_PTR(&machine_neo_display_write_obj) },
    { MP_ROM_QSTR(MP_QSTR_display_read), MP_ROM_PTR(&machine_neo_display_read_obj) },
    { MP_ROM_QSTR(MP_QSTR_key_read), MP_ROM_PTR(&machine_neo_key_read_obj) },
    { MP_ROM_QSTR(MP_QSTR_sys_info), MP_ROM_PTR(&machine_neo_sys_info_obj) },
};

STATIC MP_DEFINE_CONST_DICT(machine_neo_globals, machine_neo_globals_table);

// ============================================================================
// Macro to inject NEO functions into machine module
// ============================================================================

#define MICROPY_PY_MACHINE_EXTRA_GLOBALS \
    { MP_ROM_QSTR(MP_QSTR_cycles), MP_ROM_PTR(&machine_neo_cycles_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_slow_mode), MP_ROM_PTR(&machine_neo_slow_mode_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_step_mode), MP_ROM_PTR(&machine_neo_step_mode_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_brk_trap), MP_ROM_PTR(&machine_neo_brk_trap_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_monitor), MP_ROM_PTR(&machine_neo_monitor_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_exit), MP_ROM_PTR(&machine_neo_exit_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_flash_burn), MP_ROM_PTR(&machine_neo_flash_burn_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_display_write), MP_ROM_PTR(&machine_neo_display_write_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_display_read), MP_ROM_PTR(&machine_neo_display_read_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_key_read), MP_ROM_PTR(&machine_neo_key_read_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_sys_info), MP_ROM_PTR(&machine_neo_sys_info_obj) },
