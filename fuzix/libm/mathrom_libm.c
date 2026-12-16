/* AIM-65 NEO FUZIX libm.a implementation backed by Bank $25 Math_ROM.raw */
#include <stdint.h>
#include <neo_math.h>
#include <math.h>

typedef union {
    float    f;
    uint32_t u;
} f32bits_t;

static uint32_t f2u(float x)
{
    f32bits_t v;
    v.f = x;
    return v.u;
}

static float u2f(uint32_t u)
{
    f32bits_t v;
    v.u = u;
    return v.f;
}

float __neo_inff(void) { return u2f(0x7F800000UL); }
float __neo_nanf(void) { return u2f(0x7FC00000UL); }

int __neo_isnanf(float x)
{
    uint32_t u = f2u(x) & 0x7FFFFFFFUL;
    return u > 0x7F800000UL;
}

int __neo_isinff(float x)
{
    uint32_t u = f2u(x) & 0x7FFFFFFFUL;
    return u == 0x7F800000UL;
}

int __neo_isfinitef(float x)
{
    uint32_t u = f2u(x) & 0x7FFFFFFFUL;
    return u < 0x7F800000UL;
}

int __neo_signbitf(float x)
{
    return (f2u(x) & 0x80000000UL) != 0UL;
}

/* Direct Bank $25 Math_ROM.raw single-precision functions */
float sqrtf(float x)           { return neo_sqrtf(x); }
float sinf(float x)            { return neo_sinf(x); }
float cosf(float x)            { return neo_cosf(x); }
float tanf(float x)            { return neo_tanf(x); }
float expf(float x)            { return neo_expf(x); }
float logf(float x)            { return neo_logf(x); }
float log10f(float x)          { return neo_log10f(x); }
float atanf(float x)           { return neo_atanf(x); }
float atan2f(float y, float x) { return neo_atan2f(y, x); }

/* Bit-level & rounding operations */
float fabsf(float x)
{
    return u2f(f2u(x) & 0x7FFFFFFFUL);
}

float copysignf(float x, float y)
{
    return u2f((f2u(x) & 0x7FFFFFFFUL) | (f2u(y) & 0x80000000UL));
}

float truncf(float x)
{
    uint32_t u = f2u(x);
    uint32_t sign = u & 0x80000000UL;
    int exp = (int)((u >> 23) & 0xFFUL) - 127;
    if (exp < 0)
        return u2f(sign);
    if (exp >= 23)
        return x;
    return u2f(u & ~(0x007FFFFFUL >> exp));
}

float floorf(float x)
{
    float t;
    if (!__neo_isfinitef(x))
        return x;
    t = truncf(x);
    if (t != x && __neo_signbitf(x))
        return neo_fsubf(t, 1.0f);
    return t;
}

float ceilf(float x)
{
    float t;
    if (!__neo_isfinitef(x))
        return x;
    t = truncf(x);
    if (t != x && !__neo_signbitf(x))
        return neo_faddf(t, 1.0f);
    return t;
}

float roundf(float x)
{
    if (!__neo_isfinitef(x))
        return x;
    return __neo_signbitf(x) ? truncf(neo_fsubf(x, 0.5f))
                             : truncf(neo_faddf(x, 0.5f));
}

float fmodf(float x, float y)
{
    float ax, ay, r;
    int ex, ey;
    if (!__neo_isfinitef(x) || __neo_isnanf(y) || (f2u(y) & 0x7FFFFFFFUL) == 0UL)
        return __neo_nanf();
    if (__neo_isinff(y))
        return x;
    ax = fabsf(x);
    ay = fabsf(y);
    if (ax < ay)
        return x;
    ex = (int)((f2u(ax) >> 23) & 0xFFUL);
    ey = (int)((f2u(ay) >> 23) & 0xFFUL);
    r = ax;
    while (ex - ey > 20) {
        float s = ldexpf(ay, ex - ey - 1);
        if (r >= s)
            r = neo_fsubf(r, s);
        if ((f2u(r) & 0x7FFFFFFFUL) == 0UL)
            return copysignf(0.0f, x);
        ex = (int)((f2u(r) >> 23) & 0xFFUL);
    }
    r = neo_fsubf(r, neo_fmulf(truncf(neo_fdivf(r, ay)), ay));
    if (r < 0.0f)
        r = neo_faddf(r, ay);
    if (r >= ay)
        r = neo_fsubf(r, ay);
    return copysignf(r, x);
}

float ldexpf(float x, int exp)
{
    uint32_t u = f2u(x);
    uint32_t abs_u = u & 0x7FFFFFFFUL;
    int e;
    if (abs_u == 0UL || abs_u >= 0x7F800000UL || exp == 0)
        return x;
    e = (int)(abs_u >> 23) + exp;
    if (e <= 0)
        return u2f(u & 0x80000000UL); /* FTZ */
    if (e >= 255)
        return u2f((u & 0x80000000UL) | 0x7F800000UL);
    return u2f((u & 0x807FFFFFUL) | ((uint32_t)e << 23));
}

float frexpf(float x, int *exp)
{
    uint32_t u = f2u(x);
    uint32_t abs_u = u & 0x7FFFFFFFUL;
    if (abs_u == 0UL || abs_u >= 0x7F800000UL) {
        if (exp) *exp = 0;
        return x;
    }
    if (exp)
        *exp = (int)(abs_u >> 23) - 126;
    return u2f((u & 0x807FFFFFUL) | (126UL << 23));
}

/* Derived roots, powers & transcendentals */
float powf(float x, float y)
{
    uint32_t uy = f2u(y) & 0x7FFFFFFFUL;
    if (uy == 0UL)
        return 1.0f;
    if (__neo_isnanf(x) || __neo_isnanf(y))
        return __neo_nanf();
    if (x == 1.0f)
        return 1.0f;
    if (y == 1.0f)
        return x;
    if (__neo_isfinitef(y) && truncf(y) == y && fabsf(y) <= 1000000.0f) {
        int32_t iy = neo_f32_to_i32(y);
        return neo_fpowif(x, iy);
    }
    if ((f2u(x) & 0x7FFFFFFFUL) == 0UL)
        return (y > 0.0f) ? 0.0f : __neo_inff();
    if (__neo_signbitf(x))
        return __neo_nanf();
    return neo_expf(neo_fmulf(y, neo_logf(x)));
}

float cbrtf(float x)
{
    uint32_t abs_u = f2u(x) & 0x7FFFFFFFUL;
    float r;
    if (abs_u == 0UL || abs_u >= 0x7F800000UL)
        return x;
    r = neo_expf(neo_fmulf(neo_logf(fabsf(x)), 0.3333333432674408f));
    return copysignf(r, x);
}

float hypotf(float x, float y)
{
    float ax, ay, r;
    if (__neo_isinff(x) || __neo_isinff(y))
        return __neo_inff();
    if (__neo_isnanf(x) || __neo_isnanf(y))
        return __neo_nanf();
    ax = fabsf(x);
    ay = fabsf(y);
    if (ax < ay) {
        float t = ax; ax = ay; ay = t;
    }
    if ((f2u(ax) & 0x7FFFFFFFUL) == 0UL)
        return 0.0f;
    r = neo_fdivf(ay, ax);
    return neo_fmulf(ax, neo_sqrtf(neo_faddf(1.0f, neo_fmulf(r, r))));
}

float asinf(float x)
{
    float ax;
    if (__neo_isnanf(x))
        return x;
    ax = fabsf(x);
    if (ax > 1.0f)
        return __neo_nanf();
    if (ax == 1.0f)
        return copysignf(M_PI_2, x);
    return neo_atan2f(x, neo_sqrtf(neo_fsubf(1.0f, neo_fmulf(x, x))));
}

float acosf(float x)
{
    float ax;
    if (__neo_isnanf(x))
        return x;
    ax = fabsf(x);
    if (ax > 1.0f)
        return __neo_nanf();
    return neo_atan2f(neo_sqrtf(neo_fsubf(1.0f, neo_fmulf(x, x))), x);
}

float exp2f(float x)
{
    return neo_expf(neo_fmulf(x, M_LN2));
}

float expm1f(float x)
{
    if (fabsf(x) < 1.0e-3f)
        return neo_fmulf(x, neo_faddf(1.0f, neo_fmulf(0.5f, x)));
    return neo_fsubf(neo_expf(x), 1.0f);
}

float log2f(float x)
{
    return neo_fmulf(neo_logf(x), M_LOG2E);
}

float log1pf(float x)
{
    if (fabsf(x) < 1.0e-3f)
        return neo_fmulf(x, neo_fsubf(1.0f, neo_fmulf(0.5f, x)));
    return neo_logf(neo_faddf(1.0f, x));
}

float sinhf(float x)
{
    float ep, em;
    if (fabsf(x) < 1.0e-3f)
        return x;
    ep = neo_expf(x);
    em = neo_fdivf(1.0f, ep);
    return neo_fmulf(0.5f, neo_fsubf(ep, em));
}

float coshf(float x)
{
    float ep = neo_expf(fabsf(x));
    float em = neo_fdivf(1.0f, ep);
    return neo_fmulf(0.5f, neo_faddf(ep, em));
}

float tanhf(float x)
{
    float ax, e2;
    if (__neo_isnanf(x))
        return x;
    ax = fabsf(x);
    if (ax > 10.0f)
        return copysignf(1.0f, x);
    if (ax < 1.0e-3f)
        return x;
    e2 = neo_expf(neo_fmulf(2.0f, ax));
    return copysignf(neo_fdivf(neo_fsubf(e2, 1.0f), neo_faddf(e2, 1.0f)), x);
}

/* Classic double aliases (24-bit float32 precision via Bank $25 Math ROM) */
double sqrt(double x)            { return (double)sqrtf((float)x); }
double cbrt(double x)            { return (double)cbrtf((float)x); }
double hypot(double x, double y) { return (double)hypotf((float)x, (float)y); }
double pow(double x, double y)   { return (double)powf((float)x, (float)y); }
double ldexp(double x, int exp)  { return (double)ldexpf((float)x, exp); }
double frexp(double x, int *exp) { return (double)frexpf((float)x, exp); }
double sin(double x)             { return (double)sinf((float)x); }
double cos(double x)             { return (double)cosf((float)x); }
double tan(double x)             { return (double)tanf((float)x); }
double asin(double x)            { return (double)asinf((float)x); }
double acos(double x)            { return (double)acosf((float)x); }
double atan(double x)            { return (double)atanf((float)x); }
double atan2(double y, double x) { return (double)atan2f((float)y, (float)x); }
double exp(double x)             { return (double)expf((float)x); }
double exp2(double x)            { return (double)exp2f((float)x); }
double expm1(double x)           { return (double)expm1f((float)x); }
double log(double x)             { return (double)logf((float)x); }
double log10(double x)           { return (double)log10f((float)x); }
double log2(double x)            { return (double)log2f((float)x); }
double log1p(double x)           { return (double)log1pf((float)x); }
double sinh(double x)            { return (double)sinhf((float)x); }
double cosh(double x)            { return (double)coshf((float)x); }
double tanh(double x)            { return (double)tanhf((float)x); }
double fabs(double x)            { return (double)fabsf((float)x); }
double copysign(double x, double y) { return (double)copysignf((float)x, (float)y); }
double floor(double x)           { return (double)floorf((float)x); }
double ceil(double x)            { return (double)ceilf((float)x); }
double trunc(double x)           { return (double)truncf((float)x); }
double round(double x)           { return (double)roundf((float)x); }
float modff(float x, float *iptr)
{
    if (__neo_isnanf(x)) {
        if (iptr) *iptr = x;
        return x;
    }
    if (__neo_isinff(x)) {
        if (iptr) *iptr = x;
        return copysignf(0.0f, x);
    }
    float ip = truncf(x);
    if (iptr) *iptr = ip;
    float frac = x - ip;
    return (frac == 0.0f) ? copysignf(0.0f, x) : frac;
}

double modf(double x, double *iptr)
{
    float ip = 0.0f;
    float frac = modff((float)x, &ip);
    if (iptr) *iptr = (double)ip;
    return (double)frac;
}

double fmod(double x, double y)  { return (double)fmodf((float)x, (float)y); }
