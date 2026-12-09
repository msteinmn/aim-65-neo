#ifndef __AIM65NEO_MATH32_H
#define __AIM65NEO_MATH32_H

#include <stdint.h>

/*
 * Shared Flash Math ROM ($25:0000) C API for AIM-65 NEO (Calypsi 65816).
 * Backed by Math_ROM.raw via Bank $25 JSL jump table and $00:1000 register block.
 */

/* 32-bit signed integer math */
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

#define NEO_FPU_MODE_SW  0
#define NEO_FPU_MODE_HW  1
uint8_t neo_fpu_available(void);
uint8_t neo_fpu_set_mode(uint8_t mode);
uint8_t neo_fpu_get_mode(void);

#endif /* __AIM65NEO_MATH32_H */
