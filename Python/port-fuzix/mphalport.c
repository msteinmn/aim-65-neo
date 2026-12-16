#ifndef _BSD_SOURCE
#define _BSD_SOURCE
#endif

#ifndef NO_QSTR
#include <unistd.h>
#include <stdlib.h>
#include <errno.h>
#include <signal.h>
#include <termios.h>
#include <time.h>
#include <sys/times.h>
#endif

#include "py/stream.h"
#include "py/runtime.h"
#include "py/mphal.h"
#include "py/mpstate.h"
#include "shared/runtime/interrupt_char.h"

volatile uint8_t fuzix_mp_sigint_pending = 0;

#ifndef NO_QSTR
static struct termios orig_tio;
static uint8_t tio_saved = 0;
static uint8_t tio_raw_active = 0;

static unsigned char rx_buf[64];
static uint8_t rx_pos = 0;
static uint8_t rx_len = 0;

static void fuzix_sigint_handler(int sig) {
    (void)sig;
    signal(SIGINT, fuzix_sigint_handler);
    rx_pos = 0;
    rx_len = 0;
    fuzix_mp_sigint_pending = 1;
}
#endif

void fuzix_mp_handle_sigint(void) {
    fuzix_mp_sigint_pending = 0;
    if (mp_interrupt_char >= 0) {
        mp_sched_keyboard_interrupt();
    }
}

void fuzix_tty_leave_raw(void) {
    #ifndef NO_QSTR
    if (tio_saved && tio_raw_active) {
        tcsetattr(0, TCSANOW, &orig_tio);
        tio_raw_active = 0;
    }
    #endif
}

void fuzix_tty_enter_raw(void) {
    #ifndef NO_QSTR
    if (!isatty(0)) {
        return;
    }
    if (!tio_saved) {
        if (tcgetattr(0, &orig_tio) != 0) {
            return;
        }
        tio_saved = 1;
        atexit(fuzix_tty_leave_raw);
    }
    if (!tio_raw_active) {
        struct termios raw = orig_tio;
        /* Character-at-a-time input for MicroPython readline/raw-REPL; keep ISIG
           so Ctrl-C generates SIGINT during compute loops. Clear OPOST because
           MicroPython stdout_helpers already emits explicit "\r\n" line endings. */
        raw.c_iflag &= (tcflag_t)~(ICRNL | INLCR | IGNCR | IXON);
        raw.c_oflag &= (tcflag_t)~(OPOST);
        raw.c_lflag &= (tcflag_t)~(ICANON | ECHO | ECHOE | ECHOK);
        raw.c_cc[VMIN] = 1;
        raw.c_cc[VTIME] = 0;
        tcsetattr(0, TCSANOW, &raw);
        tio_raw_active = 1;
    }
    #endif
}

void fuzix_hal_init(void) {
    #ifndef NO_QSTR
    signal(SIGINT, fuzix_sigint_handler);
    #endif
}

int mp_hal_stdin_rx_chr(void) {
    #ifndef NO_QSTR
    for (;;) {
        if (fuzix_mp_sigint_pending) {
            fuzix_mp_sigint_pending = 0;
            rx_pos = 0;
            rx_len = 0;
            if (mp_interrupt_char >= 0) {
                mp_sched_keyboard_interrupt();
                mp_handle_pending(true);
                continue;
            }
            return 0x03;
        }
        if (rx_pos < rx_len) {
            unsigned char ch = rx_buf[rx_pos++];
            if (mp_interrupt_char >= 0 && (int)ch == mp_interrupt_char) {
                rx_pos = 0;
                rx_len = 0;
                mp_sched_keyboard_interrupt();
                mp_handle_pending(true);
                continue;
            }
            return (int)ch;
        }
        int n = read(0, rx_buf, sizeof(rx_buf));
        if (n > 0) {
            rx_pos = 0;
            rx_len = (uint8_t)n;
            continue;
        }
        if (n == 0) {
            /* EOF on pipe / redirected stdin -> Ctrl-D (0x04) exits REPL cleanly */
            return 0x04;
        }
        if (errno == EINTR) {
            if (fuzix_mp_sigint_pending) {
                fuzix_mp_sigint_pending = 0;
                rx_pos = 0;
                rx_len = 0;
                if (mp_interrupt_char >= 0) {
                    mp_sched_keyboard_interrupt();
                    mp_handle_pending(true);
                    continue;
                }
                return 0x03;
            }
            mp_handle_pending(true);
            continue;
        }
        return 0x04;
    }
    #else
    return 0;
    #endif
}

mp_uint_t mp_hal_stdout_tx_strn(const char *str, size_t len) {
    #ifndef NO_QSTR
    size_t sent = 0;
    while (sent < len) {
        size_t chunk = len - sent;
        if (chunk > 256U) {
            chunk = 256U;
        }
        int n = write(1, str + sent, chunk);
        if (n > 0) {
            sent += (size_t)n;
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else {
            break;
        }
    }
    return (mp_uint_t)sent;
    #else
    (void)str;
    return (mp_uint_t)len;
    #endif
}

mp_uint_t mp_hal_stdio_poll(mp_uint_t poll_flags) {
    (void)poll_flags;
    return 0;
}

mp_uint_t mp_hal_ticks_ms(void) {
    #ifndef NO_QSTR
    struct tms t;
    times(&t);
    /* FUZIX AIM-65 NEO runs at 100 Hz (10 ms per tick) */
    return (mp_uint_t)((uint32_t)t.tms_etime * 10UL);
    #else
    return 0;
    #endif
}

mp_uint_t mp_hal_ticks_us(void) {
    return mp_hal_ticks_ms() * 1000U;
}

mp_uint_t mp_hal_ticks_cpu(void) {
    return mp_hal_ticks_ms();
}

void mp_hal_delay_ms(mp_uint_t ms) {
    #ifndef NO_QSTR
    mp_uint_t start = mp_hal_ticks_ms();
    while ((mp_uint_t)(mp_hal_ticks_ms() - start) < ms) {
        if (fuzix_mp_sigint_pending) {
            fuzix_mp_handle_sigint();
        }
        mp_handle_pending(true);
        mp_uint_t rem = ms - (mp_uint_t)(mp_hal_ticks_ms() - start);
        if (rem >= 1000U) {
            sleep(1);
        }
    }
    #else
    (void)ms;
    #endif
}

void mp_hal_delay_us(mp_uint_t us) {
    if (us >= 1000U) {
        mp_hal_delay_ms(us / 1000U);
    }
}
