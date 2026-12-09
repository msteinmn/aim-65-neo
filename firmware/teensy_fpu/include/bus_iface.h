#pragma once

#include <cstdint>
#include "fpu_core.h"

namespace neo_fpu {

// Rev B Optimal Fast GPIO Masks (Teensy 4.1 IMXRT1062)
static constexpr uint32_t MASK_SYS_PH2 = (1u << 2);     // Pin 1  -> GPIO6[2]
static constexpr uint32_t MASK_T_RDY   = (1u << 3);     // Pin 0  -> GPIO6[3] (open-drain)
static constexpr uint32_t MASK_DATA    = 0x00FF0000u;   // D0-D7  -> GPIO6[23:16]
static constexpr uint32_t MASK_ADDR_LO = 0xFF000000u;   // A0-A7  -> GPIO6[31:24]
static constexpr uint32_t MASK_T_CS    = (1u << 3);     // Pin 13 -> GPIO7[3] (LED)
static constexpr uint32_t MASK_RWB     = (1u << 23);    // Pin 30 -> GPIO8[23]
static constexpr uint32_t MASK_OEB     = (1u << 22);    // Pin 31 -> GPIO8[22]

// Optional open-drain /T_RDY wait-state stretching during REG_CMD execution.
// Keep 0 for initial 4 MHz bring-up; set to 1 at 8 MHz to guard cold-cache transcendentals.
#ifndef NEO_FPU_USE_TRDY_WAIT
#define NEO_FPU_USE_TRDY_WAIT 0
#endif

template <typename BusIO>
inline void service_bus_cycle(FpuCore& core, BusIO& io) {
    // 1. Idle fast-exit if /T_CS is high
    if (io.gpio7_psr() & MASK_T_CS) {
        return;
    }

    // 2. Wait for SYS_PH2 high while /T_CS stays low.
    //    CRITICAL: Never drive D0-D7 while SYS_PH2 is low (65C816 drives BA0-BA7).
    uint32_t g6 = io.gpio6_psr();
    while (!(g6 & MASK_SYS_PH2)) {
        if (io.gpio7_psr() & MASK_T_CS) {
            return; // Combinational address glitch ended before PHI2 high
        }
        g6 = io.gpio6_psr();
    }

    const bool rwb = (io.gpio8_psr() & MASK_RWB) != 0u;
    const uint8_t off = static_cast<uint8_t>((g6 >> 24) & 0x3Fu);

    if (rwb) {
        // CPU READ: fetch register value, mask IRQs, and RE-VALIDATE bus state
        // before driving D0-D7 (prevents contention if an ISR fired before disable_irq).
        const uint8_t out = core.read(off);
        io.disable_irq();
        if (!(io.gpio6_psr() & MASK_SYS_PH2) ||
            (io.gpio7_psr() & MASK_T_CS) ||
            !(io.gpio8_psr() & MASK_RWB)) {
            io.enable_irq();
            return;
        }
        io.gpio6_dr_clear(MASK_DATA);
        io.gpio6_dr_set(static_cast<uint32_t>(out) << 16);
        io.gpio6_gdir_set(MASK_DATA);
        while ((io.gpio6_psr() & MASK_SYS_PH2) && !(io.gpio7_psr() & MASK_T_CS)) {
            // Hold data valid through SYS_PH2 high while /T_CS stays low
        }
        io.gpio6_gdir_clear(MASK_DATA); // Immediate Hi-Z (~5-8 ns on 600 MHz M7)
        io.enable_irq();
    } else {
        // CPU WRITE: sample continuously across SYS_PH2 high to latch settled write data
        uint32_t last_g6 = g6;
        while (true) {
            uint32_t cur = io.gpio6_psr();
            if (!(cur & MASK_SYS_PH2) || (io.gpio7_psr() & MASK_T_CS)) {
                break;
            }
            last_g6 = cur;
        }
        const uint8_t w_off = static_cast<uint8_t>((last_g6 >> 24) & 0x3Fu);
        const uint8_t in    = static_cast<uint8_t>((last_g6 >> 16) & 0xFFu);
#if NEO_FPU_USE_TRDY_WAIT
        if (w_off == REG_CMD) {
            // Strictly open-drain LOW on /T_RDY (Pin 0 / GPIO6[3]): never DR_SET!
            io.gpio6_dr_clear(MASK_T_RDY);
            io.gpio6_gdir_set(MASK_T_RDY);
            core.write(w_off, in);
            io.gpio6_gdir_clear(MASK_T_RDY); // Release /T_RDY back to Hi-Z
            return;
        }
#endif
        core.write(w_off, in);
        // SYS_PH2 is already low (or /T_CS high); return immediately so back-to-back
        // 16-bit STA cycles ($A840->$A841 with continuous /T_CS low) are captured cleanly.
    }
}

} // namespace neo_fpu
