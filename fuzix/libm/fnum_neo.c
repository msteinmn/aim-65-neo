/* Float32-safe _fnum() for Calypsi 65816 FUZIX libm.a (sizeof(double) == 4).
 * Matches upstream vfprintf.c:
 *   extern void _fnum(double val, char fmt, int prec, char *ptmp);
 * Handles %f, %e, %E, %g, %G, -0.0, NaN, and +/-Inf across the full binary32
 * range without overflowing FLT_MAX_10_EXP (38) or vfprintf's 94-byte buffer. */
#include <stdint.h>
#include <stddef.h>

static uint32_t f32_to_bits(float x)
{
    union { float f; uint32_t u; } v;
    v.f = x;
    return v.u;
}

static char *emit_str(char *p, const char *s)
{
    while (*s)
        *p++ = *s++;
    return p;
}

static int extract_digits(float x, int ndig, char *dig)
{
    int i, n, sig;
    sig = (ndig < 9) ? ndig : 9;
    for (i = 0; i < sig; i++) {
        n = (int)x;
        if (n < 0) n = 0;
        if (n > 9) n = 9;
        dig[i] = (char)('0' + n);
        x = (x - (float)n) * 10.0f;
    }
    for (; i < ndig; i++)
        dig[i] = '0';

    if (ndig <= 9 && (int)x >= 5) {
        for (i = ndig - 1; i >= 0; i--) {
            if (dig[i] < '9') {
                dig[i]++;
                return 0;
            }
            dig[i] = '0';
        }
        dig[0] = '1';
        return 1;
    }
    return 0;
}

void _fnum(double val, char fmt, int prec, char *buf)
{
    float x = (float)val;
    uint32_t bits = f32_to_bits(x);
    uint32_t abs_bits = bits & 0x7FFFFFFFUL;
    int neg = (int)(bits >> 31);
    int upper = (fmt == 'E' || fmt == 'G');
    char mode = (char)((fmt >= 'A' && fmt <= 'Z') ? (fmt - 'A' + 'a') : fmt);
    char *p = buf;
    char dig[64];
    int exp10 = 0;
    int strip_zeros = 0;
    int i, ndig, carry;

    if (abs_bits > 0x7F800000UL) {
        p = emit_str(p, upper ? "NAN" : "nan");
        *p = '\0';
        return;
    }
    if (neg)
        *p++ = '-';
    if (abs_bits == 0x7F800000UL) {
        p = emit_str(p, upper ? "INF" : "inf");
        *p = '\0';
        return;
    }

    if (prec < 0)
        prec = 6;
    if (prec > 16)
        prec = 16;

    if (neg)
        x = -x;

    if (abs_bits != 0UL) {
        int guard = 0;
        if (x >= 1.0e32f) { x /= 1.0e32f; exp10 += 32; }
        if (x >= 1.0e16f) { x /= 1.0e16f; exp10 += 16; }
        if (x >= 1.0e8f)  { x /= 1.0e8f;  exp10 += 8;  }
        if (x >= 1.0e4f)  { x /= 1.0e4f;  exp10 += 4;  }
        if (x >= 1.0e2f)  { x /= 1.0e2f;  exp10 += 2;  }
        if (x >= 10.0f)   { x /= 10.0f;   exp10 += 1;  }

        if (x < 1.0e-31f) { x *= 1.0e32f; exp10 -= 32; }
        if (x < 1.0e-15f) { x *= 1.0e16f; exp10 -= 16; }
        if (x < 1.0e-7f)  { x *= 1.0e8f;  exp10 -= 8;  }
        if (x < 1.0e-3f)  { x *= 1.0e4f;  exp10 -= 4;  }
        if (x < 1.0e-1f)  { x *= 1.0e2f;  exp10 -= 2;  }
        while (x >= 10.0f && guard++ < 8) { x /= 10.0f; exp10++; }
        guard = 0;
        while (x < 1.0f && x > 0.0f && guard++ < 8) { x *= 10.0f; exp10--; }
    }

    if (mode == 'g') {
        int sig = (prec == 0) ? 1 : prec;
        int eff_exp = exp10;
        strip_zeros = 1;
        if (abs_bits != 0UL) {
            carry = extract_digits(x, sig, dig);
            eff_exp = exp10 + carry;
        }
        if (eff_exp < -4 || eff_exp >= sig) {
            mode = 'e';
            prec = sig - 1;
        } else {
            mode = 'f';
            prec = sig - 1 - eff_exp;
            if (prec < 0)
                prec = 0;
        }
    }

    if (mode == 'e') {
        int eabs;
        ndig = prec + 1;
        if (abs_bits == 0UL) {
            for (i = 0; i < ndig; i++)
                dig[i] = '0';
            exp10 = 0;
        } else {
            carry = extract_digits(x, ndig, dig);
            if (carry)
                exp10++;
        }
        *p++ = dig[0];
        if (prec > 0) {
            char *dotp = p;
            *p++ = '.';
            for (i = 1; i <= prec; i++)
                *p++ = dig[i];
            if (strip_zeros) {
                while (p > dotp + 1 && p[-1] == '0')
                    p--;
                if (p == dotp + 1)
                    p = dotp;
            }
        }
        *p++ = upper ? 'E' : 'e';
        if (exp10 < 0) {
            *p++ = '-';
            eabs = -exp10;
        } else {
            *p++ = '+';
            eabs = exp10;
        }
        *p++ = (char)('0' + (eabs / 10));
        *p++ = (char)('0' + (eabs % 10));
        *p = '\0';
        return;
    }

    if (abs_bits == 0UL) {
        *p++ = '0';
        if (prec > 0 && !strip_zeros) {
            *p++ = '.';
            for (i = 0; i < prec; i++)
                *p++ = '0';
        }
        *p = '\0';
        return;
    }

    ndig = exp10 + 1 + prec;
    if (ndig <= 0) {
        int round_up = (ndig == 0 && x >= 5.0f) ? 1 : 0;
        if (prec == 0) {
            *p++ = round_up ? '1' : '0';
        } else {
            char *dotp;
            *p++ = '0';
            dotp = p;
            *p++ = '.';
            for (i = 0; i < prec - 1; i++)
                *p++ = '0';
            *p++ = round_up ? '1' : '0';
            if (strip_zeros) {
                while (p > dotp + 1 && p[-1] == '0')
                    p--;
                if (p == dotp + 1)
                    p = dotp;
            }
        }
        *p = '\0';
        return;
    }

    if (ndig > 60)
        ndig = 60;
    carry = extract_digits(x, ndig, dig);
    if (carry) {
        exp10++;
        if (ndig < 60) {
            dig[ndig] = '0';
            ndig++;
        }
    }

    if (exp10 < 0) {
        char *dotp;
        int lead_z = -exp10 - 1;
        *p++ = '0';
        dotp = p;
        *p++ = '.';
        for (i = 0; i < lead_z; i++)
            *p++ = '0';
        for (i = 0; i < ndig; i++)
            *p++ = dig[i];
        if (strip_zeros) {
            while (p > dotp + 1 && p[-1] == '0')
                p--;
            if (p == dotp + 1)
                p = dotp;
        }
    } else {
        int int_digs = exp10 + 1;
        for (i = 0; i < int_digs; i++)
            *p++ = (i < ndig) ? dig[i] : '0';
        if (prec > 0) {
            char *dotp = p;
            *p++ = '.';
            for (i = 0; i < prec; i++) {
                int idx = int_digs + i;
                *p++ = (idx < ndig) ? dig[idx] : '0';
            }
            if (strip_zeros) {
                while (p > dotp + 1 && p[-1] == '0')
                    p--;
                if (p == dotp + 1)
                    p = dotp;
            }
        }
    }
    *p = '\0';
}
