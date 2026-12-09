#if defined(ARDUINO_TEENSY41)

#include <Arduino.h>
#include "../include/fpu_core.h"
#include "../include/bus_iface.h"

// Default 1: disable SysTick/USB IRQs once the bus-slave loop starts so no
// 4-8 MHz 65C816 bus cycles are ever dropped. Press the physical Teensy PROG
// button to reflash. Set -DNEO_FPU_DISABLE_ALL_IRQS=0 for USB auto-reboot
// during standalone bench testing.
#ifndef NEO_FPU_DISABLE_ALL_IRQS
#define NEO_FPU_DISABLE_ALL_IRQS 1
#endif

namespace {

struct Teensy41BusIO {
    inline uint32_t gpio6_psr() const { return GPIO6_PSR; }
    inline uint32_t gpio7_psr() const { return GPIO7_PSR; }
    inline uint32_t gpio8_psr() const { return GPIO8_PSR; }
    inline void gpio6_dr_clear(uint32_t m) { GPIO6_DR_CLEAR = m; }
    inline void gpio6_dr_set(uint32_t m)   { GPIO6_DR_SET = m; }
    inline void gpio6_gdir_set(uint32_t m)   { GPIO6_GDIR |= m; }
    inline void gpio6_gdir_clear(uint32_t m) { GPIO6_GDIR &= ~m; }
#if NEO_FPU_DISABLE_ALL_IRQS
    inline void disable_irq() {} // Global cpsid i already active in loop()
    inline void enable_irq()  {}
#else
    inline void disable_irq() { __disable_irq(); }
    inline void enable_irq()  { __enable_irq(); }
#endif
};

neo_fpu::FpuCore g_fpu;
Teensy41BusIO    g_bus;

// All 42 Teensy 4.1 pins start as Hi-Z inputs (Electrical Safety Rule)
static void configure_all_bus_pins_hiz() {
    for (uint8_t pin = 0; pin <= 41; ++pin) {
        pinMode(pin, INPUT);
    }
    GPIO6_GDIR &= ~(neo_fpu::MASK_DATA | neo_fpu::MASK_T_RDY);
}

} // namespace

void setup() {
    configure_all_bus_pins_hiz();
    g_fpu.reset(); // Also enables Cortex-M7 FPSCR.FZ (bit 24)
}

FASTRUN void loop() {
#if NEO_FPU_DISABLE_ALL_IRQS
    __disable_irq();
#endif
    while (true) {
        neo_fpu::service_bus_cycle(g_fpu, g_bus);
    }
}

#endif // ARDUINO_TEENSY41
