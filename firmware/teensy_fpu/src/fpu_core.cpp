#include "../include/fpu_core.h"

#include <cmath>
#include <cstring>

#if defined(ARDUINO_TEENSY41)
#include <Arduino.h>
#define NEO_FASTRUN FASTRUN
#else
#define NEO_FASTRUN
#endif

namespace neo_fpu {

namespace {

static inline void set_hw_ftz(bool enable) {
#if defined(ARDUINO_TEENSY41)
    uint32_t fpscr;
    __asm__ volatile("vmrs %0, fpscr" : "=r"(fpscr));
    if (enable) {
        fpscr |= (1u << 24);
    } else {
        fpscr &= ~(1u << 24);
    }
    __asm__ volatile("vmsr fpscr, %0" :: "r"(fpscr) : "memory");
#else
    (void)enable;
#endif
}

static inline uint32_t ftz_u32(uint32_t bits, bool ftz) {
    if (ftz && ((bits & 0x7F800000u) == 0u) && ((bits & 0x007FFFFFu) != 0u)) {
        return bits & 0x80000000u;
    }
    return bits;
}

static inline float u32_to_f32(uint32_t bits, bool ftz) {
    bits = ftz_u32(bits, ftz);
    float f;
    std::memcpy(&f, &bits, sizeof(f));
    return f;
}

static inline uint32_t f32_to_u32(float val, bool ftz) {
    if (std::isnan(val)) {
        return QNAN_BITS;
    }
    uint32_t bits;
    std::memcpy(&bits, &val, sizeof(bits));
    return ftz_u32(bits, ftz);
}

static inline uint32_t f32_pow_i(float base_f, int32_t exp_i, bool ftz) {
    if (exp_i == 0) {
        return f32_to_u32(1.0f, ftz);
    }
    if (std::isnan(base_f)) {
        return QNAN_BITS;
    }
    bool neg_exp = (exp_i < 0);
    uint32_t e = neg_exp ? (0u - static_cast<uint32_t>(exp_i))
                         : static_cast<uint32_t>(exp_i);

    if (base_f == 0.0f && neg_exp) {
        bool neg_zero = (f32_to_u32(base_f, false) & 0x80000000u) != 0u;
        return (neg_zero && (e & 1u)) ? 0xFF800000u : 0x7F800000u;
    }

    double acc = 1.0;
    double cur = static_cast<double>(base_f);
    while (e > 0u) {
        if (e & 1u) {
            acc *= cur;
        }
        e >>= 1u;
        if (e > 0u) {
            cur *= cur;
        }
    }
    if (neg_exp) {
        acc = 1.0 / acc;
    }
    return f32_to_u32(static_cast<float>(acc), ftz);
}

} // namespace

void FpuCore::reset() {
    std::memset(regs_, 0, sizeof(regs_));
    ftz_en_ = true;
    err_ = false;
    busy_ = false;
    set_hw_ftz(true);
}

uint32_t FpuCore::get_u32(uint8_t off) const {
    return static_cast<uint32_t>(regs_[off]) |
           (static_cast<uint32_t>(regs_[off + 1]) << 8) |
           (static_cast<uint32_t>(regs_[off + 2]) << 16) |
           (static_cast<uint32_t>(regs_[off + 3]) << 24);
}

void FpuCore::set_u32(uint8_t off, uint32_t v) {
    regs_[off]     = static_cast<uint8_t>(v & 0xFFu);
    regs_[off + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    regs_[off + 2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    regs_[off + 3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
}

NEO_FASTRUN uint8_t FpuCore::read(uint8_t offset) const {
    offset &= 0x3Fu;
    if (offset <= 0x0Bu) {
        return regs_[offset];
    }
    if (offset == REG_STAT) {
        return static_cast<uint8_t>(
            (busy_ ? 0x80u : 0x00u) |
            (ftz_en_ ? 0x02u : 0x00u) |
            (err_ ? 0x01u : 0x00u));
    }
    if (offset == REG_MAGIC) {
        return FPU_MAGIC_VAL;
    }
    if (offset == REG_VER) {
        return FPU_VER_VAL;
    }
    if (offset == REG_CTRL) {
        return ftz_en_ ? 0x01u : 0x00u;
    }
    return 0x00u;
}

NEO_FASTRUN void FpuCore::write(uint8_t offset, uint8_t value) {
    offset &= 0x3Fu;
    if (offset <= 0x07u) {
        regs_[offset] = value;
        return;
    }
    if (offset == REG_CMD) {
        execute(value);
        return;
    }
    if (offset == REG_CTRL) {
        ftz_en_ = (value & 0x01u) != 0u;
        if (value & 0x02u) {
            err_ = false;
        }
        set_hw_ftz(ftz_en_);
    }
}

NEO_FASTRUN void FpuCore::execute(uint8_t cmd) {
    if (cmd == 0xFFu) {
        reset();
        return;
    }
    if (cmd > 21u) {
        err_ = true;
        return;
    }

    busy_ = true;
    err_ = false;

    const uint32_t a_u = get_u32(REG_A_LO);
    const uint32_t b_u = get_u32(REG_B_LO);
    const int32_t  a_i = static_cast<int32_t>(a_u);
    const int32_t  b_i = static_cast<int32_t>(b_u);
    const float    a_f = u32_to_f32(a_u, ftz_en_);
    const float    b_f = u32_to_f32(b_u, ftz_en_);

    switch (cmd) {
        // --- 32-bit signed integer ops (0..4) ---
        case 0: // MATH_I32_NEG
            set_u32(REG_A_LO, 0u - a_u);
            break;
        case 1: // MATH_I32_MUL
            set_u32(REG_A_LO, a_u * b_u);
            break;
        case 2: // MATH_I32_DIVMOD (truncates toward zero)
            if (b_i == 0) {
                set_u32(REG_A_LO, 0u);
                set_u32(REG_R_LO, 0u);
            } else if (a_i == INT32_MIN && b_i == -1) {
                set_u32(REG_A_LO, static_cast<uint32_t>(INT32_MIN));
                set_u32(REG_R_LO, 0u);
            } else {
                set_u32(REG_A_LO, static_cast<uint32_t>(a_i / b_i));
                set_u32(REG_R_LO, static_cast<uint32_t>(a_i % b_i));
            }
            break;
        case 3: // MATH_I32_POW
            if (b_i < 0) {
                set_u32(REG_A_LO, 0u);
            } else {
                uint32_t res = 1u;
                uint32_t base = a_u;
                uint32_t exp = static_cast<uint32_t>(b_i);
                while (exp > 0u) {
                    if (exp & 1u) res *= base;
                    base *= base;
                    exp >>= 1u;
                }
                set_u32(REG_A_LO, res);
            }
            break;
        case 4: // MATH_I32_CMP
            set_u32(REG_R_LO, (a_i < b_i) ? 0xFFFFu : ((a_i > b_i) ? 1u : 0u));
            break;

        // --- Conversions & IEEE-754 core FP (5..11) ---
        case 5: // MATH_I32_TO_F32
            set_u32(REG_A_LO, f32_to_u32(static_cast<float>(a_i), ftz_en_));
            break;
        case 6: // MATH_F32_TO_I32
            if (std::isnan(a_f) || std::isinf(a_f)) {
                set_u32(REG_A_LO, 0u);
            } else {
                float t = std::truncf(a_f);
                if (t >= 2147483648.0f) {
                    set_u32(REG_A_LO, 0x7FFFFFFFu);
                } else if (t <= -2147483648.0f) {
                    set_u32(REG_A_LO, 0x80000000u);
                } else {
                    set_u32(REG_A_LO, static_cast<uint32_t>(static_cast<int32_t>(t)));
                }
            }
            break;
        case 7: // MATH_F32_ADD
            set_u32(REG_A_LO, f32_to_u32(a_f + b_f, ftz_en_));
            break;
        case 8: // MATH_F32_SUB
            set_u32(REG_A_LO, f32_to_u32(a_f - b_f, ftz_en_));
            break;
        case 9: // MATH_F32_MUL
            set_u32(REG_A_LO, f32_to_u32(a_f * b_f, ftz_en_));
            break;
        case 10: // MATH_F32_DIV
            if (b_f == 0.0f) {
                if (a_f == 0.0f || std::isnan(a_f)) {
                    set_u32(REG_A_LO, QNAN_BITS);
                } else {
                    uint32_t sign = (a_u ^ b_u) & 0x80000000u;
                    set_u32(REG_A_LO, sign | 0x7F800000u);
                }
            } else {
                set_u32(REG_A_LO, f32_to_u32(a_f / b_f, ftz_en_));
            }
            break;
        case 11: { // MATH_F32_CMP (-0.0 == +0.0)
            float af = (a_f == 0.0f) ? 0.0f : a_f;
            float bf = (b_f == 0.0f) ? 0.0f : b_f;
            set_u32(REG_R_LO, (af < bf) ? 0xFFFFu : ((af > bf) ? 1u : 0u));
            break;
        }

        // --- Roots, powers & transcendentals (12..21) ---
        case 12: // MATH_F32_SQRT
            if (std::isnan(a_f) || a_f < 0.0f) {
                set_u32(REG_A_LO, QNAN_BITS);
            } else if (a_f == 0.0f) {
                set_u32(REG_A_LO, a_u & 0x80000000u);
            } else {
                set_u32(REG_A_LO, f32_to_u32(std::sqrtf(a_f), ftz_en_));
            }
            break;
        case 13: // MATH_F32_POW_I
            set_u32(REG_A_LO, f32_pow_i(a_f, b_i, ftz_en_));
            break;
        case 14: // MATH_F32_SIN
            set_u32(REG_A_LO, (std::isnan(a_f) || std::isinf(a_f))
                                  ? QNAN_BITS
                                  : f32_to_u32(std::sinf(a_f), ftz_en_));
            break;
        case 15: // MATH_F32_COS
            set_u32(REG_A_LO, (std::isnan(a_f) || std::isinf(a_f))
                                  ? QNAN_BITS
                                  : f32_to_u32(std::cosf(a_f), ftz_en_));
            break;
        case 16: // MATH_F32_TAN
            set_u32(REG_A_LO, (std::isnan(a_f) || std::isinf(a_f))
                                  ? QNAN_BITS
                                  : f32_to_u32(std::tanf(a_f), ftz_en_));
            break;
        case 17: // MATH_F32_EXP
            set_u32(REG_A_LO, f32_to_u32(std::expf(a_f), ftz_en_));
            break;
        case 18: // MATH_F32_LOG
            if (std::isnan(a_f) || a_f < 0.0f) {
                set_u32(REG_A_LO, QNAN_BITS);
            } else if (a_f == 0.0f) {
                set_u32(REG_A_LO, 0xFF800000u);
            } else {
                set_u32(REG_A_LO, f32_to_u32(std::logf(a_f), ftz_en_));
            }
            break;
        case 19: // MATH_F32_LOG10
            if (std::isnan(a_f) || a_f < 0.0f) {
                set_u32(REG_A_LO, QNAN_BITS);
            } else if (a_f == 0.0f) {
                set_u32(REG_A_LO, 0xFF800000u);
            } else {
                set_u32(REG_A_LO, f32_to_u32(std::log10f(a_f), ftz_en_));
            }
            break;
        case 20: // MATH_F32_ATAN
            set_u32(REG_A_LO, f32_to_u32(std::atanf(a_f), ftz_en_));
            break;
        case 21: // MATH_F32_ATAN2
            set_u32(REG_A_LO, f32_to_u32(std::atan2f(a_f, b_f), ftz_en_));
            break;
        default:
            break;
    }

    busy_ = false;
}

} // namespace neo_fpu

#ifdef NEO_FPU_BUILD_SHARED
extern "C" {
void* teensy_fpu_create() { return new neo_fpu::FpuCore(); }
void teensy_fpu_destroy(void* h) { delete static_cast<neo_fpu::FpuCore*>(h); }
void teensy_fpu_reset(void* h) { static_cast<neo_fpu::FpuCore*>(h)->reset(); }
uint8_t teensy_fpu_read(void* h, uint8_t off) {
    return static_cast<neo_fpu::FpuCore*>(h)->read(off);
}
void teensy_fpu_write(void* h, uint8_t off, uint8_t val) {
    static_cast<neo_fpu::FpuCore*>(h)->write(off, val);
}
}
#endif
