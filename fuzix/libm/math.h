#ifndef _MATH_H
#define _MATH_H

/* AIM-65 NEO FUZIX <math.h> backed by Flash Bank $25 Math_ROM.raw (IEEE-754 float32) */

#define M_E         2.71828182845904523536f
#define M_LOG2E     1.44269504088896340736f
#define M_LOG10E    0.43429448190325182765f
#define M_LN2       0.69314718055994530942f
#define M_LN10      2.30258509299404568402f
#define M_PI        3.14159265358979323846f
#define M_PI_2      1.57079632679489661923f
#define M_PI_4      0.78539816339744830962f
#define M_1_PI      0.31830988618379067154f
#define M_2_PI      0.63661977236758134308f
#define M_2_SQRTPI  1.12837916709551257390f
#define M_SQRT2     1.41421356237309504880f
#define M_SQRT1_2   0.70710678118654752440f

extern float __neo_inff(void);
extern float __neo_nanf(void);
extern int   __neo_isnanf(float x);
extern int   __neo_isinff(float x);
extern int   __neo_isfinitef(float x);
extern int   __neo_signbitf(float x);

#define INFINITY    (__neo_inff())
#define NAN         (__neo_nanf())
#define HUGE_VALF   (__neo_inff())
#define HUGE_VAL    ((double)__neo_inff())

#define isnan(x)    __neo_isnanf((float)(x))
#define isinf(x)    __neo_isinff((float)(x))
#define isfinite(x) __neo_isfinitef((float)(x))
#define signbit(x)  __neo_signbitf((float)(x))

/* Single-precision (float32) entry points */
float sqrtf(float x);
float cbrtf(float x);
float hypotf(float x, float y);
float powf(float x, float y);
float ldexpf(float x, int exp);
float frexpf(float x, int *exp);

float sinf(float x);
float cosf(float x);
float tanf(float x);
float asinf(float x);
float acosf(float x);
float atanf(float x);
float atan2f(float y, float x);

float expf(float x);
float exp2f(float x);
float expm1f(float x);
float logf(float x);
float log10f(float x);
float log2f(float x);
float log1pf(float x);

float sinhf(float x);
float coshf(float x);
float tanhf(float x);

float fabsf(float x);
float copysignf(float x, float y);
float floorf(float x);
float ceilf(float x);
float truncf(float x);
float roundf(float x);
float fmodf(float x, float y);
float modff(float x, float *iptr);
double modf(double x, double *iptr);

/* Classic double entry points (delegated to Bank $25 float32, 24-bit mantissa) */
double sqrt(double x);
double cbrt(double x);
double hypot(double x, double y);
double pow(double x, double y);
double ldexp(double x, int exp);
double frexp(double x, int *exp);

double sin(double x);
double cos(double x);
double tan(double x);
double asin(double x);
double acos(double x);
double atan(double x);
double atan2(double y, double x);

double exp(double x);
double exp2(double x);
double expm1(double x);
double log(double x);
double log10(double x);
double log2(double x);
double log1p(double x);

double sinh(double x);
double cosh(double x);
double tanh(double x);

double fabs(double x);
double copysign(double x, double y);
double floor(double x);
double ceil(double x);
double trunc(double x);
double round(double x);
double fmod(double x, double y);

#endif /* _MATH_H */
