#!/usr/bin/env bash
set -euo pipefail

mkdir -p /tmp/calypsi_repros
cd /tmp/calypsi_repros

cc65816 --version

cat <<'EOF' > bug1_volatile.c
extern int custom_setjmp(void *buf);
extern void custom_longjmp(int v);

int test_volatile_local(int *base) {
    int *volatile sp = base;
    long buf[6];
    if (custom_setjmp(buf) == 0) {
        sp++;
        custom_longjmp(1);
        return 0;
    } else {
        return (sp > base) ? 1 : -1;
    }
}
EOF

# Bug 2 uses /tmp/calypsi_repros/bug2_parse.c (generated via cc65816 -E on unpatched parse.c)

cat <<'EOF' > bug3_mod32.c
#include <stdint.h>

int32_t py_modulo(int32_t dividend, int32_t divisor) {
    dividend %= divisor;
    if ((dividend < 0 && divisor > 0) || (dividend > 0 && divisor < 0)) {
        dividend += divisor;
    }
    return dividend;
}
EOF

cat <<'EOF' > bug4_shift.c
#include <stdint.h>

uint8_t shift_right_7(int16_t x) {
    return (uint8_t)(x >> 7);
}

uint8_t shift_right_9(int16_t x) {
    return (uint8_t)(x >> 9);
}
EOF

cat <<'EOF' > bug5_bitfield.c
#include <stdint.h>

typedef union {
    float f;
    struct {
        uint32_t frc : 23;
        uint32_t exp : 8;
        uint32_t sgn : 1;
    } p;
    uint32_t i;
} float_union_t;

float adjust_exp(float num, int dec_exp) {
    float_union_t res = { num };
    res.p.exp += dec_exp;
    return res.f;
}
EOF

cat <<'EOF' > bug6_flt_cast.c
#include <stdint.h>

uintptr_t bad_small_int(float val) {
    return (((uintptr_t)((intptr_t)val)) << 2) | 1;
}

uintptr_t fixed_small_int(float val) {
    volatile intptr_t ival = (intptr_t)val;
    return (((uintptr_t)ival) << 2) | 1;
}
EOF

FLAGS="--core=65816 --code-model=large --data-model=large -O1 --no-cross-call"
cc65816 $FLAGS -o bug1_volatile.o --list-file=bug1_volatile.lst bug1_volatile.c
if [[ -f bug2_parse.c ]]; then
    cc65816 $FLAGS -o bug2_parse.o --list-file=bug2_parse.lst bug2_parse.c
fi
cc65816 $FLAGS -o bug3_mod32.o   --list-file=bug3_mod32.lst   bug3_mod32.c
cc65816 $FLAGS -o bug4_shift.o   --list-file=bug4_shift.lst   bug4_shift.c
cc65816 $FLAGS -o bug5_bitfield.o --list-file=bug5_bitfield.lst bug5_bitfield.c
cc65816 $FLAGS -o bug6_flt_cast.o --list-file=bug6_flt_cast.lst bug6_flt_cast.c

echo "=== BUG 1 (check if volatile sp is kept on stack across custom_setjmp) ==="
grep -n -A 45 "test_volatile_local:" bug1_volatile.lst

echo "=== BUG 2 (preprocessed parse.c mp_unary_op call site) ==="
if [[ -f bug2_parse.lst ]]; then
    grep -n -C 15 "mp_unary_op" bug2_parse.lst | tail -n 35
else
    echo "SKIP: /tmp/calypsi_repros/bug2_parse.c not present"
fi

echo "=== BUG 3 (check if _Dp+4..7 is used across _Mod32) ==="
grep -n -A 45 "py_modulo:" bug3_mod32.lst

echo "=== BUG 4 (check >> 7 and >> 9 assembly) ==="
grep -n -A 25 "shift_right_7:\|shift_right_9:" bug4_shift.lst

echo "=== BUG 5 (check if res.p.exp += dec_exp still shifts 16-bit A by 23) ==="
grep -n -A 45 "adjust_exp:" bug5_bitfield.lst

echo "=== BUG 6 (check if bad_small_int calls _Float32ToUInt32 instead of _Float32ToSInt32) ==="
grep -n -A 20 "bad_small_int:\|fixed_small_int:" bug6_flt_cast.lst
