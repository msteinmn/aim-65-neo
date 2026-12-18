#ifndef __DEVTTY_DOT_H__
#define __DEVTTY_DOT_H__

#define NEO_TIOC_CARRIER 0x004EU

extern void tty_poll(void);
extern void plt_interrupt(void);
extern int neo_tty_close(uint_fast8_t minor);
extern int neo_tty_ioctl(uint_fast8_t minor, uarg_t request, char *data);
extern void tty_mux_bye(void);

extern uint8_t neo_disp_present;
extern uint8_t neo_tty5_active;
extern uint8_t neo_kbd_present;
extern void neo_console_init(void);
extern void neo_console_reset_kbd(uint8_t preserve_caps);
extern void neo_console_shutdown(void);
extern void neo_kbd_irq_drain(void);
extern void neo_kbd_poll_fast(void);
extern irqflags_t __cpu_di(void);
extern void __cpu_irqrestore(irqflags_t f);
extern void neo_kbd_poll(void);
extern void neo_lcd_putc(uint8_t c);
extern void neo_lcd_flush(void);

#endif
