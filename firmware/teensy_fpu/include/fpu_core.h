#pragma once

#include <cstdint>

namespace neo_fpu {

static constexpr uint8_t FPU_MAGIC_VAL = 0x54u; // 'T'
static constexpr uint8_t FPU_VER_VAL   = 0x10u; // v1.0
static constexpr uint32_t QNAN_BITS    = 0x7FC00000u;

// Register offsets within $00:A840-$00:A87F
static constexpr uint8_t REG_A_LO  = 0x00u;
static constexpr uint8_t REG_B_LO  = 0x04u;
static constexpr uint8_t REG_R_LO  = 0x08u;
static constexpr uint8_t REG_CMD   = 0x0Cu;
static constexpr uint8_t REG_STAT  = 0x0Du;
static constexpr uint8_t REG_MAGIC = 0x0Eu;
static constexpr uint8_t REG_VER   = 0x0Fu;
static constexpr uint8_t REG_CTRL  = 0x10u;

class FpuCore {
public:
    FpuCore() { reset(); }

    void reset();
    uint8_t read(uint8_t offset) const;
    void write(uint8_t offset, uint8_t value);

    bool ftz_enabled() const { return ftz_en_; }
    bool has_error() const { return err_; }

private:
    uint8_t regs_[12]; // [0..3]=A, [4..7]=B, [8..11]=R (little-endian)
    bool ftz_en_;
    bool err_;
    volatile bool busy_;

    uint32_t get_u32(uint8_t off) const;
    void set_u32(uint8_t off, uint32_t v);
    void execute(uint8_t cmd);
};

} // namespace neo_fpu

#ifdef NEO_FPU_BUILD_SHARED
extern "C" {
void*   teensy_fpu_create();
void    teensy_fpu_destroy(void* handle);
void    teensy_fpu_reset(void* handle);
uint8_t teensy_fpu_read(void* handle, uint8_t offset);
void    teensy_fpu_write(void* handle, uint8_t offset, uint8_t value);
}
#endif
