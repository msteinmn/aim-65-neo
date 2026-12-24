#include "awk.h"
#include <stdlib.h>
#include <string.h>

static int is_ws(char c)
{
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v';
}

/* Parse optional leading numeric prefix; sets *all_consumed if entire trimmed string was numeric. */
static awk_num_t parse_num_core(const char *s, int *had_digits, int *all_consumed)
{
    const char *p = s;
    int neg = 0;
    awk_num_t val = AWK_I32_TO_N(0);
    int digits = 0;

    *had_digits = 0;
    *all_consumed = 0;
    if (!p)
        return val;
    while (is_ws(*p))
        p++;
    if (*p == '-') { neg = 1; p++; }
    else if (*p == '+') { p++; }

    while (*p >= '0' && *p <= '9') {
        val = AWK_ADD(AWK_MUL(val, AWK_I32_TO_N(10)), AWK_I32_TO_N((int32_t)(*p - '0')));
        digits = 1;
        p++;
    }
    if (*p == '.') {
        awk_num_t scale = AWK_DIV(AWK_I32_TO_N(1), AWK_I32_TO_N(10));
        p++;
        while (*p >= '0' && *p <= '9') {
            val = AWK_ADD(val, AWK_MUL(AWK_I32_TO_N((int32_t)(*p - '0')), scale));
            scale = AWK_DIV(scale, AWK_I32_TO_N(10));
            digits = 1;
            p++;
        }
    }
    if (digits && (*p == 'e' || *p == 'E')) {
        const char *ep = p + 1;
        int eneg = 0;
        int expv = 0;
        int edig = 0;
        if (*ep == '-') { eneg = 1; ep++; }
        else if (*ep == '+') { ep++; }
        while (*ep >= '0' && *ep <= '9') {
            if (expv < 40)
                expv = expv * 10 + (*ep - '0');
            edig = 1;
            ep++;
        }
        if (edig) {
            int k;
            awk_num_t ten = AWK_I32_TO_N(10);
            p = ep;
            for (k = 0; k < expv; k++) {
                val = eneg ? AWK_DIV(val, ten) : AWK_MUL(val, ten);
            }
        }
    }
    if (neg)
        val = AWK_NEG(val);
    *had_digits = digits;
    while (is_ws(*p))
        p++;
    *all_consumed = (digits && *p == '\0') ? 1 : 0;
    return val;
}

int awk_looks_numeric(const char *s, awk_num_t *out)
{
    int had = 0, all = 0;
    awk_num_t v = parse_num_core(s, &had, &all);
    if (all && out)
        *out = v;
    return all;
}

awk_num_t awk_str_to_num(const char *s)
{
    int had = 0, all = 0;
    awk_num_t v = parse_num_core(s, &had, &all);
    return had ? v : AWK_I32_TO_N(0);
}

/* Dynamic growable string builder */
typedef struct {
    char  *buf;
    size_t len;
    size_t cap;
} sbuild_t;

static void sb_init(sbuild_t *sb, size_t init_cap)
{
    sb->cap = init_cap < 32 ? 32 : init_cap;
    sb->buf = (char *)awk_xmalloc(sb->cap);
    sb->len = 0;
    sb->buf[0] = '\0';
}

static void sb_reserve(sbuild_t *sb, size_t add)
{
    if (sb->len + add + 1 <= sb->cap)
        return;
    while (sb->len + add + 1 > sb->cap)
        sb->cap *= 2;
    sb->buf = (char *)awk_xrealloc(sb->buf, sb->cap);
}

static void sb_putc(sbuild_t *sb, char c)
{
    sb_reserve(sb, 1);
    sb->buf[sb->len++] = c;
    sb->buf[sb->len] = '\0';
}

static void sb_puts(sbuild_t *sb, const char *s, size_t n)
{
    sb_reserve(sb, n);
    if (n > 0)
        memcpy(sb->buf + sb->len, s, n);
    sb->len += n;
    sb->buf[sb->len] = '\0';
}

static size_t fmt_uint_base(unsigned long v, unsigned int base, int upper, char *dst)
{
    char tmp[32];
    size_t n = 0, i;
    const char *digs = upper ? "0123456789ABCDEF" : "0123456789abcdef";
    if (v == 0) {
        dst[0] = '0';
        dst[1] = '\0';
        return 1;
    }
    while (v > 0 && n < sizeof(tmp)) {
        tmp[n++] = digs[v % base];
        v /= base;
    }
    for (i = 0; i < n; i++)
        dst[i] = tmp[n - 1 - i];
    dst[n] = '\0';
    return n;
}

static size_t fmt_fixed(awk_num_t v, int prec, int strip_zeros, int force_sign, char *dst, size_t cap)
{
    size_t pos = 0;
    int neg = 0;
    awk_num_t av;
    awk_num_t round_add;
    int k;

    if (prec < 0) prec = 6;
    if (prec > 9) prec = 9;

    if (AWK_ISNAN(v)) {
        strncpy(dst, "nan", cap - 1);
        dst[cap - 1] = '\0';
        return strlen(dst);
    }
    if (AWK_ISINF(v)) {
        const char *s = (AWK_CMP(v, AWK_I32_TO_N(0)) < 0) ? "-inf" : "inf";
        strncpy(dst, s, cap - 1);
        dst[cap - 1] = '\0';
        return strlen(dst);
    }

    if (AWK_CMP(v, AWK_I32_TO_N(0)) < 0) {
        neg = 1;
        av = AWK_NEG(v);
    } else {
        av = v;
    }

    /* Half-ULP rounding at precision `prec` */
    round_add = AWK_DIV(AWK_I32_TO_N(5), AWK_I32_TO_N(10));
    for (k = 0; k < prec; k++)
        round_add = AWK_DIV(round_add, AWK_I32_TO_N(10));
    av = AWK_ADD(av, round_add);

    if (neg && pos + 1 < cap) dst[pos++] = '-';
    else if (!neg && force_sign == 1 && pos + 1 < cap) dst[pos++] = '+';
    else if (!neg && force_sign == 2 && pos + 1 < cap) dst[pos++] = ' ';

    /* Integer part (handle values > 2e9 via scientific fallback) */
    if (AWK_CMP(av, AWK_I32_TO_N(2000000000L)) >= 0) {
        /* Switch to scientific notation */
        int exp10 = 0;
        awk_num_t ten = AWK_I32_TO_N(10);
        awk_num_t m = (AWK_CMP(v, AWK_I32_TO_N(0)) < 0) ? AWK_NEG(v) : v;
        while (AWK_CMP(m, ten) >= 0 && exp10 < 38) {
            m = AWK_DIV(m, ten);
            exp10++;
        }
        pos += fmt_fixed(m, prec > 0 ? prec : 6, strip_zeros, 0, dst + pos, cap - pos);
        if (pos + 6 < cap) {
            dst[pos++] = 'e';
            dst[pos++] = '+';
            if (exp10 < 10) dst[pos++] = '0';
            pos += fmt_uint_base((unsigned long)exp10, 10, 0, dst + pos);
        }
        dst[pos] = '\0';
        return pos;
    }

    {
        int32_t ipart = AWK_N_TO_I32(AWK_TRUNC(av));
        awk_num_t frac = AWK_SUB(av, AWK_I32_TO_N(ipart));
        char ibuf[24];
        size_t ilen = fmt_uint_base((unsigned long)ipart, 10, 0, ibuf);
        size_t i;
        for (i = 0; i < ilen && pos + 1 < cap; i++)
            dst[pos++] = ibuf[i];

        if (prec > 0 && pos + 1 < cap) {
            size_t dot_pos = pos;
            dst[pos++] = '.';
            for (k = 0; k < prec && pos + 1 < cap; k++) {
                int32_t d;
                frac = AWK_MUL(frac, AWK_I32_TO_N(10));
                d = AWK_N_TO_I32(AWK_TRUNC(frac));
                if (d < 0) d = 0;
                if (d > 9) d = 9;
                dst[pos++] = (char)('0' + d);
                frac = AWK_SUB(frac, AWK_I32_TO_N(d));
            }
            if (strip_zeros) {
                while (pos > dot_pos + 1 && dst[pos - 1] == '0')
                    pos--;
                if (pos == dot_pos + 1)
                    pos = dot_pos;
            }
        }
    }
    dst[pos] = '\0';
    return pos;
}

static size_t fmt_sci(awk_num_t v, int prec, int upper, int strip_zeros, int force_sign, char *dst, size_t cap)
{
    size_t pos = 0;
    int neg = 0;
    int exp10 = 0;
    awk_num_t av;
    awk_num_t zero = AWK_I32_TO_N(0);
    awk_num_t one = AWK_I32_TO_N(1);
    awk_num_t ten = AWK_I32_TO_N(10);

    if (prec < 0) prec = 6;
    if (prec > 8) prec = 8;

    if (AWK_ISNAN(v) || AWK_ISINF(v))
        return fmt_fixed(v, prec, 0, force_sign, dst, cap);

    if (AWK_CMP(v, zero) < 0) {
        neg = 1;
        av = AWK_NEG(v);
    } else {
        av = v;
    }

    if (AWK_CMP(av, zero) > 0) {
        while (AWK_CMP(av, ten) >= 0 && exp10 < 38) {
            av = AWK_DIV(av, ten);
            exp10++;
        }
        while (AWK_CMP(av, one) < 0 && exp10 > -38) {
            av = AWK_MUL(av, ten);
            exp10--;
        }
    }

    if (neg && pos + 1 < cap) dst[pos++] = '-';
    else if (!neg && force_sign == 1 && pos + 1 < cap) dst[pos++] = '+';
    else if (!neg && force_sign == 2 && pos + 1 < cap) dst[pos++] = ' ';

    pos += fmt_fixed(av, prec, strip_zeros, 0, dst + pos, cap - pos);
    if (pos + 6 < cap) {
        int ae = exp10 < 0 ? -exp10 : exp10;
        dst[pos++] = upper ? 'E' : 'e';
        dst[pos++] = exp10 < 0 ? '-' : '+';
        if (ae < 10) dst[pos++] = '0';
        pos += fmt_uint_base((unsigned long)ae, 10, 0, dst + pos);
    }
    dst[pos] = '\0';
    return pos;
}

static size_t fmt_general(awk_num_t v, int prec, int upper, int force_sign, char *dst, size_t cap)
{
    awk_num_t zero = AWK_I32_TO_N(0);
    awk_num_t av = (AWK_CMP(v, zero) < 0) ? AWK_NEG(v) : v;
    int exp10 = 0;

    if (prec <= 0) prec = 1;
    if (AWK_ISNAN(v) || AWK_ISINF(v))
        return fmt_fixed(v, prec, 0, force_sign, dst, cap);

    /* Exact integer fast path (POSIX awk prints exact integers without decimal/sci up to 2^23) */
    {
        awk_num_t tr = AWK_TRUNC(av);
        if (AWK_CMP(av, tr) == 0 && AWK_CMP(av, AWK_I32_TO_N(10000000L)) < 0) {
            size_t pos = 0;
            int32_t iv = AWK_N_TO_I32(tr);
            if (AWK_CMP(v, zero) < 0 && iv != 0 && pos + 1 < cap) dst[pos++] = '-';
            else if (AWK_CMP(v, zero) >= 0 && force_sign == 1 && pos + 1 < cap) dst[pos++] = '+';
            else if (AWK_CMP(v, zero) >= 0 && force_sign == 2 && pos + 1 < cap) dst[pos++] = ' ';
            pos += fmt_uint_base((unsigned long)iv, 10, 0, dst + pos);
            return pos;
        }
    }

    if (AWK_CMP(av, zero) > 0) {
        awk_num_t m = av;
        awk_num_t one = AWK_I32_TO_N(1);
        awk_num_t ten = AWK_I32_TO_N(10);
        while (AWK_CMP(m, ten) >= 0 && exp10 < 38) { m = AWK_DIV(m, ten); exp10++; }
        while (AWK_CMP(m, one) < 0 && exp10 > -38) { m = AWK_MUL(m, ten); exp10--; }
    }

    if (exp10 < -4 || exp10 >= prec)
        return fmt_sci(v, prec - 1, upper, 1, force_sign, dst, cap);
    return fmt_fixed(v, prec - 1 - exp10, 1, force_sign, dst, cap);
}

size_t awk_fmt_num(awk_num_t v, const char *fmt, char *dst, size_t cap)
{
    awk_val_t arg;
    char *s;
    size_t len = 0;

    /* Fast path for exact integer */
    {
        awk_num_t zero = AWK_I32_TO_N(0);
        awk_num_t av = (AWK_CMP(v, zero) < 0) ? AWK_NEG(v) : v;
        awk_num_t tr = AWK_TRUNC(av);
        if (AWK_CMP(av, tr) == 0 && AWK_CMP(av, AWK_I32_TO_N(10000000L)) < 0) {
            size_t pos = 0;
            int32_t iv = AWK_N_TO_I32(tr);
            if (AWK_CMP(v, zero) < 0 && iv != 0 && pos + 1 < cap)
                dst[pos++] = '-';
            pos += fmt_uint_base((unsigned long)iv, 10, 0, dst + pos);
            return pos;
        }
    }

    if (!fmt || !fmt[0] || strcmp(fmt, "%.6g") == 0)
        return fmt_general(v, 6, 0, 0, dst, cap);

    arg = val_num(v);
    s = awk_do_sprintf(fmt, &arg, 1, &len);
    if (len >= cap)
        len = cap - 1;
    memcpy(dst, s, len);
    dst[len] = '\0';
    free(s);
    return len;
}

static void sb_pad(sbuild_t *sb, const char *s, size_t slen, int width, int left, char padc)
{
    int pad = width - (int)slen;
    if (pad < 0) pad = 0;
    if (!left) {
        while (pad-- > 0)
            sb_putc(sb, padc);
    }
    sb_puts(sb, s, slen);
    if (left) {
        while (pad-- > 0)
            sb_putc(sb, ' ');
    }
}

char *awk_do_sprintf(const char *fmt, const awk_val_t *args, int nargs, size_t *out_len)
{
    sbuild_t sb;
    const char *p = fmt ? fmt : "";
    int ai = 0;
    char numbuf[64];

    sb_init(&sb, 64);

    while (*p) {
        if (*p != '%') {
            sb_putc(&sb, *p++);
            continue;
        }
        p++;
        if (*p == '%') {
            sb_putc(&sb, '%');
            p++;
            continue;
        }

        {
            int left = 0, zero_pad = 0, force_sign = 0;
            int width = 0, prec = -1;
            char spec;

            while (*p == '-' || *p == '+' || *p == ' ' || *p == '0' || *p == '#') {
                if (*p == '-') left = 1;
                else if (*p == '0') zero_pad = 1;
                else if (*p == '+') force_sign = 1;
                else if (*p == ' ' && force_sign == 0) force_sign = 2;
                p++;
            }
            if (*p == '*') {
                p++;
                if (ai < nargs) width = (int)AWK_N_TO_I32(val_to_num(&args[ai++]));
                if (width < 0) { left = 1; width = -width; }
            } else {
                while (*p >= '0' && *p <= '9') {
                    width = width * 10 + (*p - '0');
                    p++;
                }
            }
            if (*p == '.') {
                p++;
                prec = 0;
                if (*p == '*') {
                    p++;
                    if (ai < nargs) prec = (int)AWK_N_TO_I32(val_to_num(&args[ai++]));
                    if (prec < 0) prec = -1;
                } else {
                    while (*p >= '0' && *p <= '9') {
                        prec = prec * 10 + (*p - '0');
                        p++;
                    }
                }
            }
            if (*p == 'l' || *p == 'h')
                p++;
            spec = *p ? *p++ : '\0';

            if (spec == 's') {
                awk_val_t tmpv = (ai < nargs) ? val_copy(&args[ai++]) : val_str("", 0);
                size_t slen = 0;
                const char *ss = val_to_str(&tmpv, "%.6g", numbuf, sizeof(numbuf), &slen);
                if (prec >= 0 && (size_t)prec < slen)
                    slen = (size_t)prec;
                sb_pad(&sb, ss, slen, width, left, ' ');
                val_free(&tmpv);
            } else if (spec == 'c') {
                char ch = '\0';
                if (ai < nargs) {
                    const awk_val_t *v = &args[ai++];
                    if ((v->flags & VAL_STR) && !(v->flags & VAL_NUM) && v->str && v->len > 0)
                        ch = v->str[0];
                    else
                        ch = (char)AWK_N_TO_I32(val_to_num(v));
                }
                sb_pad(&sb, &ch, 1, width, left, ' ');
            } else if (spec == 'd' || spec == 'i' || spec == 'u' ||
                       spec == 'x' || spec == 'X' || spec == 'o') {
                awk_num_t nv = (ai < nargs) ? val_to_num(&args[ai++]) : AWK_I32_TO_N(0);
                int32_t iv = AWK_N_TO_I32(nv);
                size_t nlen = 0;
                char padc = (zero_pad && !left && prec < 0) ? '0' : ' ';
                if (spec == 'd' || spec == 'i') {
                    unsigned long uv;
                    if (iv < 0) {
                        numbuf[nlen++] = '-';
                        uv = (unsigned long)(-(long)iv);
                    } else {
                        if (force_sign == 1) numbuf[nlen++] = '+';
                        else if (force_sign == 2) numbuf[nlen++] = ' ';
                        uv = (unsigned long)iv;
                    }
                    nlen += fmt_uint_base(uv, 10, 0, numbuf + nlen);
                } else {
                    unsigned int base = (spec == 'o') ? 8U : (spec == 'u') ? 10U : 16U;
                    unsigned long uv = (unsigned long)(uint32_t)iv;
                    nlen = fmt_uint_base(uv, base, spec == 'X', numbuf);
                }
                if (padc == '0' && (numbuf[0] == '-' || numbuf[0] == '+' || numbuf[0] == ' ') && width > (int)nlen) {
                    sb_putc(&sb, numbuf[0]);
                    sb_pad(&sb, numbuf + 1, nlen - 1, width - 1, 0, '0');
                } else {
                    sb_pad(&sb, numbuf, nlen, width, left, padc);
                }
            } else if (spec == 'f' || spec == 'F' || spec == 'e' || spec == 'E' ||
                       spec == 'g' || spec == 'G') {
                awk_num_t nv = (ai < nargs) ? val_to_num(&args[ai++]) : AWK_I32_TO_N(0);
                size_t nlen;
                char padc = (zero_pad && !left) ? '0' : ' ';
                if (spec == 'f' || spec == 'F')
                    nlen = fmt_fixed(nv, prec < 0 ? 6 : prec, 0, force_sign, numbuf, sizeof(numbuf));
                else if (spec == 'e' || spec == 'E')
                    nlen = fmt_sci(nv, prec < 0 ? 6 : prec, spec == 'E', 0, force_sign, numbuf, sizeof(numbuf));
                else
                    nlen = fmt_general(nv, prec < 0 ? 6 : prec, spec == 'G', force_sign, numbuf, sizeof(numbuf));
                if (padc == '0' && (numbuf[0] == '-' || numbuf[0] == '+' || numbuf[0] == ' ') && width > (int)nlen) {
                    sb_putc(&sb, numbuf[0]);
                    sb_pad(&sb, numbuf + 1, nlen - 1, width - 1, 0, '0');
                } else {
                    sb_pad(&sb, numbuf, nlen, width, left, padc);
                }
            } else if (spec != '\0') {
                sb_putc(&sb, '%');
                sb_putc(&sb, spec);
            }
        }
    }

    if (out_len)
        *out_len = sb.len;
    return sb.buf;
}
