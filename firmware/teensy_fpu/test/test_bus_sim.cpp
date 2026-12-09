#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>

#include "bus_iface.h"
#include "fpu_core.h"

using namespace neo_fpu;

// Real AIM-65 NEO low address byte for $00:A840-$00:A87F always has A6=1, A7=0 ($40..$7F).
static inline uint8_t hw_addr_lo(uint8_t off) {
    return static_cast<uint8_t>(0x40u | (off & 0x3Fu));
}

struct BusTick {
    bool    t_cs_n;
    bool    sys_ph2;
    bool    rwb;
    uint8_t addr_lo;
    uint8_t cpu_data;
};

struct MockBusIO {
    std::vector<BusTick> wave;
    size_t   idx = 0;
    size_t   isr_stall_on_disable = 0; // Optional simulated ISR delay injected at disable_irq()
    uint32_t gdir6 = 0;
    uint32_t dr6 = 0;
    bool     irq_disabled = false;
    bool     must_release_now = false;
    int      trdy_assert_count = 0;
    std::vector<uint8_t> captured_reads;

    const BusTick& cur() const {
        return wave[idx < wave.size() ? idx : wave.size() - 1];
    }

    bool done() const { return idx + 1 >= wave.size(); }

    uint32_t gpio6_psr() {
        const auto& t = cur();
        bool driving = (gdir6 & MASK_DATA) != 0u;
        if (driving) {
            assert(!must_release_now && "CONTENTION: Firmware failed to release D0-D7 on edge!");
            assert(t.rwb && "CONTENTION: Teensy drove D0-D7 during RWB=0 write!");
            assert(irq_disabled && "SAFETY: IRQs enabled while driving D0-D7!");
            if (!t.sys_ph2) {
                must_release_now = true;
            }
        }
        uint32_t v = (static_cast<uint32_t>(t.addr_lo) << 24) |
                     (static_cast<uint32_t>(t.cpu_data) << 16) |
                     (t.sys_ph2 ? MASK_SYS_PH2 : 0u);
        if (idx + 1 < wave.size()) ++idx;
        return v;
    }

    uint32_t gpio7_psr() {
        assert(!must_release_now && "CONTENTION: Touched GPIO7 instead of releasing D0-D7!");
        const auto& t = cur();
        if ((gdir6 & MASK_DATA) && t.t_cs_n) {
            must_release_now = true;
        }
        return t.t_cs_n ? MASK_T_CS : 0u;
    }

    uint32_t gpio8_psr() {
        assert(!must_release_now && "CONTENTION: Touched GPIO8 instead of releasing D0-D7!");
        return cur().rwb ? MASK_RWB : 0u;
    }

    void gpio6_dr_clear(uint32_t m) { dr6 &= ~m; }

    void gpio6_dr_set(uint32_t m) {
        // ELECTRICAL SAFETY: /T_RDY is strictly open-drain — NEVER drive it actively HIGH!
        assert((m & MASK_T_RDY) == 0u && "SAFETY: Attempted to actively drive /T_RDY HIGH!");
        dr6 |= m;
    }

    void gpio6_gdir_set(uint32_t m) {
        const auto& t = cur();
        if (m & MASK_DATA) {
            assert(t.sys_ph2 && "CONTENTION: Started driving D0-D7 while SYS_PH2 was low!");
            assert(t.rwb && "CONTENTION: Started driving D0-D7 during RWB=0 write!");
            assert(!t.t_cs_n && "CONTENTION: Started driving D0-D7 with /T_CS high!");
            assert(irq_disabled && "SAFETY: Started driving D0-D7 with IRQs enabled!");
            captured_reads.push_back(static_cast<uint8_t>((dr6 >> 16) & 0xFFu));
        }
        if (m & MASK_T_RDY) {
#if !NEO_FPU_USE_TRDY_WAIT
            assert(false && "SAFETY: /T_RDY driven while NEO_FPU_USE_TRDY_WAIT==0!");
#endif
            assert((dr6 & MASK_T_RDY) == 0u && "SAFETY: /T_RDY output data bit was HIGH!");
            ++trdy_assert_count;
        }
        gdir6 |= m;
    }

    void gpio6_gdir_clear(uint32_t m) {
        gdir6 &= ~m;
        if ((gdir6 & MASK_DATA) == 0u) {
            must_release_now = false;
        }
    }

    void disable_irq() {
        if (isr_stall_on_disable > 0) {
            idx = (idx + isr_stall_on_disable < wave.size())
                      ? (idx + isr_stall_on_disable)
                      : (wave.size() - 1);
            isr_stall_on_disable = 0;
        }
        irq_disabled = true;
    }

    void enable_irq() {
        assert((gdir6 & MASK_DATA) == 0u && "SAFETY: Re-enabled IRQs while still driving D0-D7!");
        irq_disabled = false;
    }
};

static void append_read_cycle(
    std::vector<BusTick>& w, uint8_t off, bool keep_cs_low = false, int high_ticks = 3) {
    const uint8_t alo = hw_addr_lo(off);
    w.push_back({false, false, true, alo, 0x00}); // PHI2=0, BA=$00
    for (int i = 0; i < high_ticks; ++i) {
        w.push_back({false, true, true, alo, 0xAA}); // PHI2=1, read window
    }
    w.push_back({false, false, true, alo, 0x25}); // PHI2=0, next BA=$25
    if (!keep_cs_low) {
        w.push_back({true, false, true, 0x00, 0x25});
    }
}

static void append_write_cycle(
    std::vector<BusTick>& w, uint8_t off, uint8_t val, bool keep_cs_low = false, int settle_ticks = 2) {
    const uint8_t alo = hw_addr_lo(off);
    w.push_back({false, false, false, alo, 0x00}); // PHI2=0, BA=$00
    w.push_back({false, true,  false, alo, 0x00}); // PHI2=1, pre-t_MDS stale byte
    for (int i = 0; i < settle_ticks; ++i) {
        w.push_back({false, true, false, alo, val}); // PHI2=1, settled CPU write data
    }
    w.push_back({false, false, false, alo, 0x25}); // PHI2=0, next BA=$25
    if (!keep_cs_low) {
        w.push_back({true, false, false, 0x00, 0x25});
    }
}

static void run_wave(FpuCore& core, MockBusIO& io, int max_iters = 128) {
    for (int i = 0; i < max_iters && !io.done(); ++i) {
        service_bus_cycle(core, io);
        assert((io.gdir6 & MASK_DATA) == 0u);
        assert((io.gdir6 & MASK_T_RDY) == 0u);
        assert(!io.must_release_now);
        assert(!io.irq_disabled);
    }
    assert(io.done());
}

static uint8_t sim_cpu_read(FpuCore& core, uint8_t off, int high_ticks = 3) {
    MockBusIO io;
    append_read_cycle(io.wave, off, false, high_ticks);
    run_wave(core, io);
    assert(io.captured_reads.size() == 1);
    assert(io.trdy_assert_count == 0);
    return io.captured_reads[0];
}

static int sim_cpu_write(FpuCore& core, uint8_t off, uint8_t val, int settle_ticks = 2) {
    MockBusIO io;
    append_write_cycle(io.wave, off, val, false, settle_ticks);
    run_wave(core, io);
    assert(io.captured_reads.empty());
    return io.trdy_assert_count;
}

static void sim_write_u32_burst(FpuCore& core, uint8_t base_off, uint32_t u) {
    MockBusIO io;
    append_write_cycle(io.wave, base_off + 0, static_cast<uint8_t>(u & 0xFFu), true);
    append_write_cycle(io.wave, base_off + 1, static_cast<uint8_t>((u >> 8) & 0xFFu), true);
    append_write_cycle(io.wave, base_off + 2, static_cast<uint8_t>((u >> 16) & 0xFFu), true);
    append_write_cycle(io.wave, base_off + 3, static_cast<uint8_t>((u >> 24) & 0xFFu), false);
    run_wave(core, io);
    assert(io.captured_reads.empty());
    assert(io.trdy_assert_count == 0);
}

static uint32_t sim_read_u32_burst(FpuCore& core, uint8_t base_off) {
    MockBusIO io;
    append_read_cycle(io.wave, base_off + 0, true);
    append_read_cycle(io.wave, base_off + 1, true);
    append_read_cycle(io.wave, base_off + 2, true);
    append_read_cycle(io.wave, base_off + 3, false);
    run_wave(core, io);
    assert(io.captured_reads.size() == 4);
    assert(io.trdy_assert_count == 0);
    return static_cast<uint32_t>(io.captured_reads[0]) |
           (static_cast<uint32_t>(io.captured_reads[1]) << 8) |
           (static_cast<uint32_t>(io.captured_reads[2]) << 16) |
           (static_cast<uint32_t>(io.captured_reads[3]) << 24);
}

static uint32_t f32_bits(float f) {
    uint32_t u;
    std::memcpy(&u, &f, 4);
    return u;
}

static float bits_f32(uint32_t u) {
    float f;
    std::memcpy(&f, &u, 4);
    return f;
}

int main() {
    FpuCore core;

    // 1. Real $40..$7F low-address byte probe (A6=1, A7=0)
    assert(sim_cpu_read(core, REG_MAGIC) == 0x54u);
    assert(sim_cpu_read(core, REG_VER) == 0x10u);
    assert((sim_cpu_read(core, REG_STAT) & 0x83u) == 0x02u);
    assert(sim_cpu_read(core, 0x11u) == 0x00u);
    assert(sim_cpu_read(core, 0x3Fu) == 0x00u);

    // 2. Back-to-back 16-bit STA/LDA bursts with /T_CS continuously LOW + /T_RDY check
    sim_write_u32_burst(core, REG_A_LO, f32_bits(2.0f));
    sim_write_u32_burst(core, REG_B_LO, f32_bits(3.0f));
    int trdy_hits = sim_cpu_write(core, REG_CMD, 21u); // ATAN2(2.0, 3.0)
#if NEO_FPU_USE_TRDY_WAIT
    assert(trdy_hits == 1);
#else
    assert(trdy_hits == 0);
#endif
    assert((sim_cpu_read(core, REG_STAT) & 0x80u) == 0u);
    assert(std::fabs(bits_f32(sim_read_u32_burst(core, REG_A_LO)) - std::atan2f(2.0f, 3.0f)) < 1e-6f);

    // 3. Full Math_ROM.raw teensy_divmod_op sequence (-100000 / 333) with zero idle gaps
    {
        MockBusIO io;
        uint32_t a = static_cast<uint32_t>(-100000);
        uint32_t b = 333u;
        for (int i = 0; i < 4; ++i) append_write_cycle(io.wave, REG_B_LO + i, (b >> (8 * i)) & 0xFFu, true);
        for (int i = 0; i < 4; ++i) append_write_cycle(io.wave, REG_A_LO + i, (a >> (8 * i)) & 0xFFu, true);
        append_write_cycle(io.wave, REG_CMD, 2u, true); // MATH_I32_DIVMOD
        append_read_cycle(io.wave, REG_STAT, true);
        for (int i = 0; i < 4; ++i) append_read_cycle(io.wave, REG_A_LO + i, true);
        for (int i = 0; i < 4; ++i) append_read_cycle(io.wave, REG_R_LO + i, i < 3);
        run_wave(core, io, 256);
        assert(io.captured_reads.size() == 9);
        assert((io.captured_reads[0] & 0x80u) == 0u);
        uint32_t q = 0, r = 0;
        for (int i = 0; i < 4; ++i) {
            q |= static_cast<uint32_t>(io.captured_reads[1 + i]) << (8 * i);
            r |= static_cast<uint32_t>(io.captured_reads[5 + i]) << (8 * i);
        }
        assert(static_cast<int32_t>(q) == -300);
        assert(static_cast<int32_t>(r) == -100);
    }

    // 4. Worst-case short 8 MHz pulse (3 high ticks) vs. long 1 Hz slow-mode pulse (20 high ticks)
    assert(sim_cpu_read(core, REG_MAGIC, 3) == 0x54u);
    assert(sim_cpu_read(core, REG_MAGIC, 20) == 0x54u);
    sim_cpu_write(core, REG_A_LO, 0x5Au, 1);
    assert(sim_cpu_read(core, REG_A_LO, 3) == 0x5Au);
    sim_cpu_write(core, REG_A_LO, 0xA5u, 20);
    assert(sim_cpu_read(core, REG_A_LO, 20) == 0xA5u);

    // 5. ISR-stall contention injection: stall right before disable_irq() into PHI2=0 / RWB=0 / /T_CS=1
    for (int mode = 0; mode < 3; ++mode) {
        MockBusIO io;
        io.isr_stall_on_disable = 2; // Jumps past PHI2=1 into hazardous phase
        BusTick hazard = (mode == 0) ? BusTick{false, false, true,  hw_addr_lo(REG_MAGIC), 0x25}  // PHI2=0 (BA!)
                       : (mode == 1) ? BusTick{true,  true,  true,  0x00,                  0xAA}  // /T_CS=1
                                     : BusTick{false, true,  false, hw_addr_lo(REG_A_LO),  0x77}; // RWB=0 write!
        io.wave = {
            {false, false, true, hw_addr_lo(REG_MAGIC), 0x00},
            {false, true,  true, hw_addr_lo(REG_MAGIC), 0xAA}, // step 2 exits here
            {false, true,  true, hw_addr_lo(REG_MAGIC), 0xAA},
            hazard,                                            // disable_irq() lands here!
            hazard,
        };
        service_bus_cycle(core, io);
        assert(io.captured_reads.empty() && "CONTENTION: Drove bus after ISR stall!");
        assert((io.gdir6 & MASK_DATA) == 0u);
        assert(!io.irq_disabled);
    }

    // 6. Early /T_CS deassertion while SYS_PH2 is still HIGH (address hold skew)
    {
        MockBusIO io;
        io.wave = {
            {false, false, true, hw_addr_lo(REG_MAGIC), 0x00},
            {false, true,  true, hw_addr_lo(REG_MAGIC), 0xAA},
            {false, true,  true, hw_addr_lo(REG_MAGIC), 0xAA},
            {false, true,  true, hw_addr_lo(REG_MAGIC), 0xAA},
            {true,  true,  true, 0x00,                  0xAA}, // /T_CS rises while PHI2=1
            {true,  false, true, 0x00,                  0x25},
        };
        service_bus_cycle(core, io);
        assert(io.captured_reads.size() == 1 && io.captured_reads[0] == 0x54u);
        assert((io.gdir6 & MASK_DATA) == 0u);
        assert(!io.must_release_now);
        assert(!io.irq_disabled);
    }

    // 7. FPU_CTRL FTZ toggle, invalid opcodes (22, 128, 254), CLEAR_ERR, $FF soft reset
    const uint32_t subnorm = 0x00000001u;
    sim_cpu_write(core, REG_CTRL, 0x01u);
    sim_write_u32_burst(core, REG_A_LO, subnorm);
    sim_write_u32_burst(core, REG_B_LO, 0u);
    sim_cpu_write(core, REG_CMD, 7u);
    assert(sim_read_u32_burst(core, REG_A_LO) == 0u);

    sim_cpu_write(core, REG_CTRL, 0x00u);
    sim_write_u32_burst(core, REG_A_LO, subnorm);
    sim_write_u32_burst(core, REG_B_LO, 0u);
    sim_cpu_write(core, REG_CMD, 7u);
    assert(sim_read_u32_burst(core, REG_A_LO) == subnorm);

    for (uint8_t bad : {uint8_t(22), uint8_t(128), uint8_t(254)}) {
        sim_cpu_write(core, REG_CMD, bad);
        assert((sim_cpu_read(core, REG_STAT) & 0x01u) == 0x01u);
        assert(sim_read_u32_burst(core, REG_A_LO) == subnorm);
        sim_cpu_write(core, REG_CTRL, 0x02u);
        assert((sim_cpu_read(core, REG_STAT) & 0x03u) == 0x00u);
    }
    sim_cpu_write(core, REG_CMD, 0xFFu);
    assert((sim_cpu_read(core, REG_STAT) & 0x83u) == 0x02u);
    assert(sim_read_u32_burst(core, REG_A_LO) == 0u);

    // 8. Combinational /T_CS glitches confined to PHI2=0 (both RWB=1 and RWB=0)
    for (bool rwb : {true, false}) {
        MockBusIO glitch;
        glitch.wave = {
            {false, false, rwb, hw_addr_lo(REG_CMD), 0x00},
            {true,  false, rwb, hw_addr_lo(REG_CMD), 0x00},
        };
        service_bus_cycle(core, glitch);
        assert(glitch.captured_reads.empty());
        assert((glitch.gdir6 & MASK_DATA) == 0u);
        assert(glitch.trdy_assert_count == 0);
    }

    std::printf("[PASS] All 8 Rev B GPIO6 protocol & contention suites passed (TRDY_WAIT=%d)!\n",
                NEO_FPU_USE_TRDY_WAIT);
    return 0;
}
