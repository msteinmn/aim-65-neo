// =============================================================================
// machine_spi_neo.c — Zero-patch wrapper for extmod/machine_spi.c on 65816
// =============================================================================
// Upstream mp_machine_soft_spi_print passes uint32_t baudrate_from_delay_half()
// to "%u" in mp_printf(). On 16-bit int targets (Calypsi 65816), uint32_t pushes
// 4 bytes while "%u" pops 2 bytes, corrupting subsequent "%s" pin-name pointers.
// Since mp_printf() is called only once in extmod/machine_spi.c, we intercept
// that single call with a typed helper using "%lu" without patching upstream.

#include "py/runtime.h"
#include "py/mpprint.h"
#include "drivers/bus/spi.h"

static int neo_soft_spi_printf(const mp_print_t *print, const char *fmt,
    uint32_t baudrate, uint8_t polarity, uint8_t phase, uint8_t firstbit,
    const char *sck, const char *mosi, const char *miso) {
    (void)fmt;
    return mp_printf(print,
        "SoftSPI(baudrate=%lu, polarity=%u, phase=%u, firstbit=%u, sck=%s, mosi=%s, miso=%s)",
        (unsigned long)baudrate,
        (unsigned int)polarity,
        (unsigned int)phase,
        (unsigned int)firstbit,
        sck, mosi, miso);
}

#define mp_printf neo_soft_spi_printf
#include "extmod/machine_spi.c"
#undef mp_printf
