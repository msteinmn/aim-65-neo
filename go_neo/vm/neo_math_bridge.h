#ifndef NEO_MATH_BRIDGE_H
#define NEO_MATH_BRIDGE_H

#include <stdint.h>

#if defined(FUZIX_NEO)
#include <neo_math.h>
#elif defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
#include <aim65neo/math32.h>
#endif

#if defined(FUZIX_NEO) || defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)

static inline int32_t vm_i32_neg(int32_t a)            { return neo_i32_neg(a); }
static inline int32_t vm_i32_mul(int32_t a, int32_t b) { return neo_i32_mul(a, b); }
static inline int32_t vm_i32_div(int32_t a, int32_t b) { return neo_i32_div(a, b); }
static inline int32_t vm_i32_mod(int32_t a, int32_t b) { return neo_i32_mod(a, b); }
static inline int     vm_i32_cmp(int32_t a, int32_t b) { return neo_i32_cmp(a, b); }

static inline float   vm_i32_to_f32(int32_t a)         { return neo_i32_to_f32(a); }
static inline int32_t vm_f32_to_i32(float a)           { return neo_f32_to_i32(a); }
static inline float   vm_f32_add(float a, float b)     { return neo_faddf(a, b); }
static inline float   vm_f32_sub(float a, float b)     { return neo_fsubf(a, b); }
static inline float   vm_f32_mul(float a, float b)     { return neo_fmulf(a, b); }
static inline float   vm_f32_div(float a, float b)     { return neo_fdivf(a, b); }
static inline int     vm_f32_cmp(float a, float b)     { return neo_fcmpf(a, b); }

#else
/* Host (Mac) native C equivalents */
static inline int32_t vm_i32_neg(int32_t a)            { return -a; }
static inline int32_t vm_i32_mul(int32_t a, int32_t b) { return a * b; }
static inline int32_t vm_i32_div(int32_t a, int32_t b) { return b ? (a / b) : 0; }
static inline int32_t vm_i32_mod(int32_t a, int32_t b) { return b ? (a % b) : 0; }
static inline int     vm_i32_cmp(int32_t a, int32_t b) { return (a > b) - (a < b); }

static inline float   vm_i32_to_f32(int32_t a)         { return (float)a; }
static inline int32_t vm_f32_to_i32(float a)           { return (int32_t)a; }
static inline float   vm_f32_add(float a, float b)     { return a + b; }
static inline float   vm_f32_sub(float a, float b)     { return a - b; }
static inline float   vm_f32_mul(float a, float b)     { return a * b; }
static inline float   vm_f32_div(float a, float b)     { return a / b; }
static inline int     vm_f32_cmp(float a, float b)     { return (a > b) - (a < b); }
#endif

#endif /* NEO_MATH_BRIDGE_H */
