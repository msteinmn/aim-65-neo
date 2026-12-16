#ifndef _NEO_MATH_H
#define _NEO_MATH_H

#include <stdint.h>

/* 32-bit signed integer math (Bank $25 Math_ROM.raw) */
int32_t neo_i32_neg(int32_t a);
int32_t neo_i32_mul(int32_t a, int32_t b);
int32_t neo_i32_div(int32_t a, int32_t b);
int32_t neo_i32_mod(int32_t a, int32_t b);
int32_t neo_i32_pow(int32_t base, int32_t exp);
int     neo_i32_cmp(int32_t a, int32_t b);

/* IEEE-754 single-precision conversions & core arithmetic */
float   neo_i32_to_f32(int32_t a);
int32_t neo_f32_to_i32(float a);
float   neo_faddf(float a, float b);
float   neo_fsubf(float a, float b);
float   neo_fmulf(float a, float b);
float   neo_fdivf(float a, float b);
int     neo_fcmpf(float a, float b);

/* IEEE-754 single-precision roots, powers & transcendentals */
float   neo_sqrtf(float x);
float   neo_fpowif(float base, int32_t exp);
float   neo_sinf(float x);
float   neo_cosf(float x);
float   neo_tanf(float x);
float   neo_expf(float x);
float   neo_logf(float x);
float   neo_log10f(float x);
float   neo_atanf(float x);
float   neo_atan2f(float y, float x);

/* Bank $25 Math ROM & Teensy 4.1 NE hardware FPU control
 * FUZIX boots in NEO_FPU_SW (0). Requesting NEO_FPU_HW (1) falls back
 * automatically to NEO_FPU_SW (0) if the Teensy 4.1 FPU is not installed. */
#define NEO_FPU_SW  0U
#define NEO_FPU_HW  1U

uint8_t neo_math_rom_available(void);
uint8_t neo_fpu_available(void);
uint8_t neo_fpu_set_mode(uint8_t mode);
uint8_t neo_fpu_get_mode(void);

static __inline uint8_t neo_fpu_enable(void)
{
    return neo_fpu_set_mode(NEO_FPU_HW);
}

static __inline void neo_fpu_disable(void)
{
    (void)neo_fpu_set_mode(NEO_FPU_SW);
}

#endif /* _NEO_MATH_H */
