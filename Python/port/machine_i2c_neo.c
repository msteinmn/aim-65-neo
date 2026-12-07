// =============================================================================
// machine_i2c_neo.c — Hardware machine.I2C via SC18IM704 on UART Channel B
// =============================================================================
// XR68M752 Channel B ($00:A908-$00:A90F) talks 9600 8N1 (no HW flow control)
// to the NXP SC18IM704 UART-to-I2C Master Bridge.
//
// Zero-patch inclusion of upstream extmod/machine_i2c.c provides the standard
// mp_machine_i2c_locals_dict (scan, readfrom, readfrom_into, writeto,
// readfrom_mem, readfrom_mem_into, writeto_mem, init).

#include <stdint.h>
#include "py/runtime.h"
#include "py/mperrno.h"
#include "extmod/modmachine.h"

// Include upstream generic I2C methods & mp_machine_i2c_locals_dict
#include "extmod/machine_i2c.c"

// XR68M752 Channel B registers ($00:A908-$00:A90F)
#define NEO_UARTB_THR_RHR   (*(volatile uint8_t __far *)0x00A908UL)
#define NEO_UARTB_LSR       (*(volatile uint8_t __far *)0x00A90DUL)
#define NEO_UART_LSR_DR     (0x01u)
#define NEO_UART_LSR_THRE   (0x20u)

// SC18IM704 internal registers & status codes
#define SC18_REG_I2CCLKL    (0x07u)
#define SC18_REG_I2CCLKH    (0x08u)
#define SC18_REG_I2CSTAT    (0x0Au)
#define SC18_STAT_OK        (0xF0u)
#define SC18_STAT_NACK_ADDR (0xF1u)
#define SC18_STAT_NACK_DATA (0xF2u)

#define SC18_RX_TIMEOUT     (200000UL)

typedef struct _machine_i2c_neo_obj_t {
    mp_obj_base_t base;
    uint8_t id;
    uint32_t freq;
} machine_i2c_neo_obj_t;



static void sc18_flush_rx(void) {
    while (NEO_UARTB_LSR & NEO_UART_LSR_DR) {
        (void)NEO_UARTB_THR_RHR;
    }
}

static void sc18_tx_byte(uint8_t b) {
    while ((NEO_UARTB_LSR & NEO_UART_LSR_THRE) == 0) {
    }
    NEO_UARTB_THR_RHR = b;
}

static int sc18_rx_byte(uint8_t *out) {
    for (uint32_t i = 0; i < SC18_RX_TIMEOUT; ++i) {
        if (NEO_UARTB_LSR & NEO_UART_LSR_DR) {
            *out = NEO_UARTB_THR_RHR;
            return 0;
        }
    }
    return -MP_ETIMEDOUT;
}

static int sc18_read_stat(uint8_t *stat_out) {
    sc18_tx_byte('R');
    sc18_tx_byte(SC18_REG_I2CSTAT);
    sc18_tx_byte('P');
    return sc18_rx_byte(stat_out);
}

static void sc18_set_freq(uint32_t freq) {
    if (freq < 10000UL) {
        freq = 10000UL;
    } else if (freq > 400000UL) {
        freq = 400000UL;
    }
    // SC18IM704 datasheet: f_I2C = 7.3728 MHz / (I2CClkL + I2CClkH)
    uint32_t total = 7372800UL / freq;
    if (total < 10UL) {
        total = 10UL;
    } else if (total > 510UL) {
        total = 510UL;
    }
    uint8_t half_lo = (uint8_t)(total / 2UL);
    uint8_t half_hi = (uint8_t)(total - half_lo);

    sc18_flush_rx();
    sc18_tx_byte('W');
    sc18_tx_byte(SC18_REG_I2CCLKL);
    sc18_tx_byte(half_lo);
    sc18_tx_byte(SC18_REG_I2CCLKH);
    sc18_tx_byte(half_hi);
    sc18_tx_byte('P');
}

static int machine_i2c_neo_transfer(mp_obj_base_t *self_in, uint16_t addr, size_t n, mp_machine_i2c_buf_t *bufs, unsigned int flags) {
    (void)self_in;
    if (addr > 0x7Fu) {
        return -MP_EINVAL;
    }

    sc18_flush_rx();

    size_t idx = 0;
    size_t total_written = 0;

    // Handle combined WRITE1 + READ (Repeated Start for readfrom_mem)
    if ((flags & MP_MACHINE_I2C_FLAG_WRITE1) && (flags & MP_MACHINE_I2C_FLAG_READ)) {
        if (n < 1 || bufs[0].len > 255u) {
            return -MP_EINVAL;
        }
        sc18_tx_byte('S');
        sc18_tx_byte((uint8_t)((addr << 1) & 0xFEu));
        sc18_tx_byte((uint8_t)bufs[0].len);
        for (size_t i = 0; i < bufs[0].len; ++i) {
            sc18_tx_byte(bufs[0].buf[i]);
        }
        idx = 1;
    }

    if (flags & MP_MACHINE_I2C_FLAG_READ) {
        size_t total_read = 0;
        for (size_t b = idx; b < n; ++b) {
            total_read += bufs[b].len;
        }
        if (total_read > 64u) {
            // Keep within XR68M752 64-byte hardware RX FIFO per transaction
            return -MP_EINVAL;
        }
        sc18_tx_byte('S');
        sc18_tx_byte((uint8_t)(((addr << 1) & 0xFEu) | 0x01u));
        sc18_tx_byte((uint8_t)total_read);
        sc18_tx_byte('P');

        for (size_t b = idx; b < n; ++b) {
            for (size_t i = 0; i < bufs[b].len; ++i) {
                int err = sc18_rx_byte(&bufs[b].buf[i]);
                if (err < 0) {
                    return err;
                }
            }
        }
    } else {
        for (size_t b = idx; b < n; ++b) {
            total_written += bufs[b].len;
        }
        if (total_written > 255u) {
            return -MP_EINVAL;
        }
        sc18_tx_byte('S');
        sc18_tx_byte((uint8_t)((addr << 1) & 0xFEu));
        sc18_tx_byte((uint8_t)total_written);
        for (size_t b = idx; b < n; ++b) {
            for (size_t i = 0; i < bufs[b].len; ++i) {
                sc18_tx_byte(bufs[b].buf[i]);
            }
        }
        sc18_tx_byte('P');
    }

    uint8_t stat = 0;
    int err = sc18_read_stat(&stat);
    if (err < 0) {
        return err;
    }
    if (stat == SC18_STAT_NACK_ADDR) {
        return -MP_ENODEV;
    }
    if (stat != SC18_STAT_OK) {
        return -MP_EIO;
    }

    return (flags & MP_MACHINE_I2C_FLAG_READ) ? 0 : (int)total_written;
}

static void machine_i2c_neo_print(const mp_print_t *print, mp_obj_t self_in, mp_print_kind_t kind) {
    (void)kind;
    machine_i2c_neo_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mp_printf(print, "I2C(%u, freq=%lu)", (unsigned int)self->id, (unsigned long)self->freq);
}

static void machine_i2c_neo_init_helper(machine_i2c_neo_obj_t *self, size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_freq };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_freq, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = -1 } },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args, pos_args, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    if (args[ARG_freq].u_int != -1) {
        if (args[ARG_freq].u_int <= 0) {
            mp_raise_ValueError(MP_ERROR_TEXT("invalid freq"));
        }
        self->freq = (uint32_t)args[ARG_freq].u_int;
    }
    sc18_set_freq(self->freq);
}

static void machine_i2c_neo_init(mp_obj_base_t *self_in, size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    machine_i2c_neo_init_helper((machine_i2c_neo_obj_t *)self_in, n_args, pos_args, kw_args);
}

static mp_obj_t machine_i2c_neo_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    (void)type;
    mp_int_t id = 0;
    if (n_args >= 1) {
        id = mp_obj_get_int(all_args[0]);
        n_args -= 1;
        all_args += 1;
    }
    if (id != 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("I2C bus id must be 0"));
    }

    machine_i2c_neo_obj_t *self = mp_obj_malloc(machine_i2c_neo_obj_t, &machine_i2c_type);
    self->id = 0;
    self->freq = 100000UL;

    mp_map_t kw_args;
    mp_map_init_fixed_table(&kw_args, n_kw, all_args + n_args);
    machine_i2c_neo_init_helper(self, n_args, all_args, &kw_args);
    return MP_OBJ_FROM_PTR(self);
}

static const mp_machine_i2c_p_t machine_i2c_neo_p = {
    .transfer_supports_write1 = true,
    .init = machine_i2c_neo_init,
    .deinit = NULL,
    .start = NULL,
    .stop = NULL,
    .read = NULL,
    .write = NULL,
    .transfer = machine_i2c_neo_transfer,
    .transfer_single = NULL,
};

MP_DEFINE_CONST_OBJ_TYPE(
    machine_i2c_type,
    MP_QSTR_I2C,
    MP_TYPE_FLAG_NONE,
    make_new, machine_i2c_neo_make_new,
    print, machine_i2c_neo_print,
    protocol, &machine_i2c_neo_p,
    locals_dict, &mp_machine_i2c_locals_dict
);
