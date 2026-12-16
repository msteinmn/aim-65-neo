#ifndef MICROPY_INCLUDED_AIM65NEO_FUZIX_MPHALPORT_H
#define MICROPY_INCLUDED_AIM65NEO_FUZIX_MPHALPORT_H

#include <stddef.h>
#include "py/mpconfig.h"
#include "py/obj.h"
#include "shared/runtime/interrupt_char.h"

mp_uint_t mp_hal_ticks_ms(void);
mp_uint_t mp_hal_ticks_us(void);
mp_uint_t mp_hal_ticks_cpu(void);
void mp_hal_delay_ms(mp_uint_t ms);
void mp_hal_delay_us(mp_uint_t us);
#define mp_hal_delay_us_fast(us) mp_hal_delay_us(us)

typedef const struct _machine_pin_obj_t *mp_hal_pin_obj_t;
#define mp_hal_pin_obj_t mp_hal_pin_obj_t
#define MP_HAL_PIN_FMT "%s"

mp_hal_pin_obj_t neo_hal_get_pin_obj(mp_obj_t pin_in);
#define mp_hal_get_pin_obj(pin) neo_hal_get_pin_obj(pin)

const char *neo_hal_pin_name(mp_hal_pin_obj_t pin);
#define mp_hal_pin_name(pin) neo_hal_pin_name(pin)

void mp_hal_pin_input(mp_hal_pin_obj_t pin);
void mp_hal_pin_output(mp_hal_pin_obj_t pin);
int mp_hal_pin_read(mp_hal_pin_obj_t pin);
void mp_hal_pin_write(mp_hal_pin_obj_t pin, int v);

int mp_hal_stdin_rx_chr(void);
mp_uint_t mp_hal_stdout_tx_strn(const char *str, size_t len);

void fuzix_tty_enter_raw(void);
void fuzix_tty_leave_raw(void);
void fuzix_hal_init(void);

#endif // MICROPY_INCLUDED_AIM65NEO_FUZIX_MPHALPORT_H
