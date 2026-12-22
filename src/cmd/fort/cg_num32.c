#include "cg_num32.h"

/* Existing DP slots from codegen65816.c */
#define DP_T0       0x00
#define DP_T1       0x02
#define DP_T2       0x04
#define DP_T3       0x06
#define DP_NEG      0x0A
#define DP_FMODE    0x18


typedef struct {
    CompilerState *cs;
    CgNum32RT     *rt;
} Num32Ctx;

static void em8(Num32Ctx *c, uint8_t b) {
    if (*c->rt->pc < c->rt->code_max) {
        c->rt->code[(*c->rt->pc)++] = b;
    } else if (c->cs->diag_kind == DIAG_NONE) {
        fn_error(c->cs, DIAG_LIMIT, 0, "Generated 65C816 code exceeds %u bytes", c->rt->code_max);
    }
}

static void em16(Num32Ctx *c, uint16_t w) {
    em8(c, (uint8_t)(w & 0xFFu));
    em8(c, (uint8_t)((w >> 8) & 0xFFu));
}

static uint16_t pc_now(const Num32Ctx *c) { return *c->rt->pc; }

static void op_lda_imm(Num32Ctx *c, uint16_t v) { em8(c, 0xA9); em16(c, v); }
static void op_lda_dp(Num32Ctx *c, uint8_t dp)  { em8(c, 0xA5); em8(c, dp); }
static void op_sta_dp(Num32Ctx *c, uint8_t dp)  { em8(c, 0x85); em8(c, dp); }
static void op_stz_dp(Num32Ctx *c, uint8_t dp)  { em8(c, 0x64); em8(c, dp); }
static void em24(Num32Ctx *c, uint32_t v) {
    em8(c, (uint8_t)(v & 0xFFu));
    em8(c, (uint8_t)((v >> 8) & 0xFFu));
    em8(c, (uint8_t)((v >> 16) & 0xFFu));
}
static void op_jsr(Num32Ctx *c, uint16_t addr)  { em8(c, 0x20); em16(c, addr); }
static void op_jsl(Num32Ctx *c, uint32_t vec)   { em8(c, 0x22); em24(c, vec); }
static void op_call_math(Num32Ctx *c, uint16_t local_addr, uint32_t rom_vec) {
    if (c->rt->use_math_rom) {
#ifdef FORT_TARGET_FUZIX
        if (c->rt->rt_mrom_in != 0u) {
            op_jsr(c, c->rt->rt_mrom_in);
            op_jsl(c, rom_vec);
            op_jsr(c, c->rt->rt_mrom_out);
            return;
        }
#endif
        op_jsl(c, rom_vec);
    } else {
        op_jsr(c, local_addr);
    }
}
static void op_jmp(Num32Ctx *c, uint16_t addr)  { em8(c, 0x4C); em16(c, addr); }
static void op_rts(Num32Ctx *c)                 { em8(c, 0x60); }
static uint16_t br_begin(Num32Ctx *c, uint8_t op) {
    em8(c, op);
    em8(c, 0x00);
    return (uint16_t)(pc_now(c) - 1u);
}

static void br_end(Num32Ctx *c, uint16_t p) {
    int32_t rel = (int32_t)pc_now(c) - (int32_t)(p + 1u);
    if (rel < -128 || rel > 127) {
        if (c->cs->diag_kind == DIAG_NONE) {
            fn_error(c->cs, DIAG_LIMIT, 0, "Internal short branch overflow in cg_num32 (%d)", (int)rel);
        }
        return;
    }
    c->rt->code[p] = (uint8_t)(int8_t)rel;
}

static void br_back(Num32Ctx *c, uint8_t op, uint16_t target) {
    int32_t rel = (int32_t)target - (int32_t)(pc_now(c) + 2u);
    em8(c, op);
    em8(c, (uint8_t)(int8_t)rel);
}

static uint16_t jmp_begin(Num32Ctx *c) {
    em8(c, 0x4C);
    em16(c, 0x0000);
    return (uint16_t)(pc_now(c) - 2u);
}

static void jmp_end(Num32Ctx *c, uint16_t p) {
    uint16_t dst = pc_now(c);
    c->rt->code[p]     = (uint8_t)(dst & 0xFFu);
    c->rt->code[p + 1] = (uint8_t)((dst >> 8) & 0xFFu);
}

/* Long conditional branch: emits inverted short branch over 3-byte JMP */
static uint16_t lbr_begin(Num32Ctx *c, uint8_t cond_op) {
    uint8_t inv = (uint8_t)(cond_op ^ 0x20u); /* BEQ<->BNE, BCC<->BCS, BMI<->BPL, BVC<->BVS */
    uint16_t skip = br_begin(c, inv);
    uint16_t jp = jmp_begin(c);
    br_end(c, skip);
    return jp;
}

/* =========================================================================
 * 1. 32-bit Integer Math: neg32_a, mul32, divmod32, cmp32, pow32
 * ========================================================================= */
#ifndef FORT_ON_FUZIX
static void emit_int32_math(Num32Ctx *c) {
    uint16_t p_loop, p1, p2, p3;

    /* ---- rt_neg32_a: A32 = -A32 ---- */
    c->rt->rt_neg32_a = pc_now(c);
    em8(c, 0x38);                           /* SEC */
    op_lda_imm(c, 0);
    em8(c, 0xE5); em8(c, DP_A32_LO);
    op_sta_dp(c, DP_A32_LO);
    op_lda_imm(c, 0);
    em8(c, 0xE5); em8(c, DP_A32_HI);
    op_sta_dp(c, DP_A32_HI);
    op_rts(c);

    /* ---- rt_mul32: A32 = A32 * B32 (low 32 bits) ---- */
    c->rt->rt_mul32 = pc_now(c);
    op_stz_dp(c, DP_R32_LO);
    op_stz_dp(c, DP_R32_HI);
    op_lda_imm(c, 32);
    op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    em8(c, 0x46); em8(c, DP_B32_HI);        /* LSR B32_HI */
    em8(c, 0x66); em8(c, DP_B32_LO);        /* ROR B32_LO */
    p1 = br_begin(c, 0x90);                 /* BCC skip */
    em8(c, 0x18);                           /* CLC */
    op_lda_dp(c, DP_R32_LO);
    em8(c, 0x65); em8(c, DP_A32_LO);
    op_sta_dp(c, DP_R32_LO);
    op_lda_dp(c, DP_R32_HI);
    em8(c, 0x65); em8(c, DP_A32_HI);
    op_sta_dp(c, DP_R32_HI);
    br_end(c, p1);
    em8(c, 0x06); em8(c, DP_A32_LO);        /* ASL A32_LO */
    em8(c, 0x26); em8(c, DP_A32_HI);        /* ROL A32_HI */
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);
    op_lda_dp(c, DP_R32_LO); op_sta_dp(c, DP_A32_LO);
    op_lda_dp(c, DP_R32_HI); op_sta_dp(c, DP_A32_HI);
    op_rts(c);

    /* ---- rt_divmod32: signed A32 / B32 -> A32 (quot), R32 (rem) ---- */
    c->rt->rt_divmod32 = pc_now(c);
    op_lda_dp(c, DP_B32_LO);
    em8(c, 0x05); em8(c, DP_B32_HI);
    p1 = br_begin(c, 0xD0);                 /* BNE non-zero */
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_stz_dp(c, DP_R32_LO); op_stz_dp(c, DP_R32_HI);
    op_rts(c);
    br_end(c, p1);

    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x8000);
    op_sta_dp(c, DP_FSGN_A);                /* rem sign = dividend sign */
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x45); em8(c, DP_B32_HI);
    em8(c, 0x29); em16(c, 0x8000);
    op_sta_dp(c, DP_FSGN);                  /* quot sign */

    op_lda_dp(c, DP_A32_HI);
    p1 = br_begin(c, 0x10);                 /* BPL a_pos */
    op_jsr(c, c->rt->rt_neg32_a);
    br_end(c, p1);

    op_lda_dp(c, DP_B32_HI);
    p1 = br_begin(c, 0x10);                 /* BPL b_pos */
    em8(c, 0x38);
    op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_B32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_B32_HI); op_sta_dp(c, DP_B32_HI);
    br_end(c, p1);

    op_stz_dp(c, DP_R32_LO);
    op_stz_dp(c, DP_R32_HI);
    op_lda_imm(c, 32);
    op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    em8(c, 0x06); em8(c, DP_A32_LO);
    em8(c, 0x26); em8(c, DP_A32_HI);
    em8(c, 0x26); em8(c, DP_R32_LO);
    em8(c, 0x26); em8(c, DP_R32_HI);
    em8(c, 0x38);
    op_lda_dp(c, DP_R32_LO);
    em8(c, 0xE5); em8(c, DP_B32_LO);
    em8(c, 0xAA);                           /* TAX */
    op_lda_dp(c, DP_R32_HI);
    em8(c, 0xE5); em8(c, DP_B32_HI);
    p1 = br_begin(c, 0x90);                 /* BCC no_sub */
    op_sta_dp(c, DP_R32_HI);
    em8(c, 0x86); em8(c, DP_R32_LO);        /* STX R32_LO */
    em8(c, 0xE6); em8(c, DP_A32_LO);
    br_end(c, p1);
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);

    op_lda_dp(c, DP_FSGN);
    p1 = br_begin(c, 0xF0);
    op_jsr(c, c->rt->rt_neg32_a);
    br_end(c, p1);

    op_lda_dp(c, DP_FSGN_A);
    p1 = br_begin(c, 0xF0);
    em8(c, 0x38);
    op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_R32_LO); op_sta_dp(c, DP_R32_LO);
    op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_R32_HI); op_sta_dp(c, DP_R32_HI);
    br_end(c, p1);
    op_rts(c);

    /* ---- rt_cmp32: signed A32 vs B32 -> A = -1 (0xFFFF), 0, +1 ---- */
    c->rt->rt_cmp32 = pc_now(c);
    em8(c, 0x38);
    op_lda_dp(c, DP_A32_LO);
    em8(c, 0xE5); em8(c, DP_B32_LO);
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0xE5); em8(c, DP_B32_HI);
    p1 = br_begin(c, 0x70);                 /* BVS ovf */
    p2 = br_begin(c, 0x30);                 /* BMI lt */
    p3 = br_begin(c, 0x80);                 /* BRA ge */
    br_end(c, p1);
    /* V=1: lt when N=0 (BPL) */
    p1 = br_begin(c, 0x30);                 /* BMI ge */
    br_end(c, p2);
    op_lda_imm(c, 0xFFFF);
    op_rts(c);
    br_end(c, p3);
    br_end(c, p1);
    em8(c, 0x05); em8(c, DP_T0);            /* ORA T0 */
    p1 = br_begin(c, 0xF0);                 /* BEQ eq */
    op_lda_imm(c, 1);
    op_rts(c);
    br_end(c, p1);
    op_lda_imm(c, 0);
    op_rts(c);

    /* ---- rt_pow32: A32 = A32 ** B32 (integer, B32 >= 0) ---- */
    c->rt->rt_pow32 = pc_now(c);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_C32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_C32_HI);
    op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_D32_LO);
    op_lda_dp(c, DP_B32_HI); op_sta_dp(c, DP_D32_HI);
    op_lda_dp(c, DP_D32_HI);
    p1 = br_begin(c, 0x10);                 /* BPL non_neg */
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);
    op_lda_imm(c, 1); op_sta_dp(c, DP_A32_LO);
    op_stz_dp(c, DP_A32_HI);

    p_loop = pc_now(c);
    op_lda_dp(c, DP_D32_LO);
    em8(c, 0x05); em8(c, DP_D32_HI);
    p1 = br_begin(c, 0xF0);                 /* BEQ done */
    op_lda_dp(c, DP_D32_LO);
    em8(c, 0x29); em16(c, 1);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_C32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_C32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_mul32);
    br_end(c, p2);
    em8(c, 0x46); em8(c, DP_D32_HI);
    em8(c, 0x66); em8(c, DP_D32_LO);
    op_lda_dp(c, DP_D32_LO);
    em8(c, 0x05); em8(c, DP_D32_HI);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x48);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x48);
    op_lda_dp(c, DP_C32_LO); op_sta_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_C32_HI); op_sta_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_mul32);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_C32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_C32_HI);
    em8(c, 0x68); op_sta_dp(c, DP_A32_HI);
    em8(c, 0x68); op_sta_dp(c, DP_A32_LO);
    br_end(c, p2);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);
    op_rts(c);
}

/* =========================================================================
 * 2. 32-bit Integer I/O: print_i32, print_i32_w, read_i32, read_i32_w
 * ========================================================================= */
#endif /* !FORT_ON_FUZIX */

static void emit_int32_io(Num32Ctx *c) {
    uint16_t p_loop, p1, p2, p3, p4;

    /* ---- rt_print_i32_w: print signed A32 in width DP_FWID (0 = unformatted) ---- */
    c->rt->rt_print_i32_w = pc_now(c);
    op_stz_dp(c, DP_NEG);
    op_lda_dp(c, DP_A32_HI);
    p1 = br_begin(c, 0x10);
    op_lda_imm(c, 1); op_sta_dp(c, DP_NEG);
    op_call_math(c, c->rt->rt_neg32_a, MATH_ROM_VEC_NEG32);
    br_end(c, p1);

    /* Extract decimal digits (reversed) into str_tmp_addr, count in DP_FBUF_LEN */
    op_stz_dp(c, DP_FBUF_LEN);
    p_loop = pc_now(c);
    op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO);
    op_stz_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_divmod32, MATH_ROM_VEC_DIVMOD);
    op_lda_dp(c, DP_R32_LO);
    em8(c, 0x18); em8(c, 0x69); em16(c, 0x0030); /* +'0' */
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);      /* LDY len */
    em8(c, 0xE2); em8(c, 0x20);             /* SEP #$20 */
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);             /* REP #$20 */
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);
    op_lda_dp(c, DP_A32_LO);
    em8(c, 0x05); em8(c, DP_A32_HI);
    br_back(c, 0xD0, p_loop);

    op_lda_dp(c, DP_NEG);
    p1 = br_begin(c, 0xF0);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xA9); em8(c, 0x2D);             /* '-' */
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);
    br_end(c, p1);

    /* Width handling */
    op_lda_dp(c, DP_FWID);
    p1 = br_begin(c, 0xF0);                 /* BEQ print_digits (unformatted) */
    em8(c, 0x38);
    em8(c, 0xE5); em8(c, DP_FBUF_LEN);      /* w - len */
    p2 = br_begin(c, 0xB0);                 /* BCS fits */
    /* Overflow: print w '*' */
    op_lda_dp(c, DP_FWID);
    op_sta_dp(c, DP_FCNT);
    p3 = pc_now(c);
    op_lda_imm(c, 0x002A);                  /* '*' */
    { op_jsr(c, c->rt->rt_unit_putc); };
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p3);
    op_rts(c);
    br_end(c, p2);
    /* Leading spaces = A -> DP_T0 */
    op_sta_dp(c, DP_T0);
    op_jsr(c, c->rt->rt_print_spaces);
    br_end(c, p1);

    /* Print str_tmp_addr[len-1 .. 0] */
    p_loop = pc_now(c);
    em8(c, 0xC6); em8(c, DP_FBUF_LEN);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0x29); em16(c, 0x00FF);
    { op_jsr(c, c->rt->rt_unit_putc); };
    op_lda_dp(c, DP_FBUF_LEN);
    br_back(c, 0xD0, p_loop);
    op_rts(c);

    /* ---- rt_print_i32: list-directed (leading space + digits) ---- */
    c->rt->rt_print_i32 = pc_now(c);
    op_lda_imm(c, 0x0020);
    { op_jsr(c, c->rt->rt_unit_putc); };
    op_stz_dp(c, DP_FWID);
    op_jmp(c, c->rt->rt_print_i32_w);

    /* ---- rt_read_i32: list-directed signed 32-bit int from UART into A32 ---- */
    c->rt->rt_read_i32 = pc_now(c);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_stz_dp(c, DP_NEG);
    p_loop = pc_now(c);
    { op_jsr(c, c->rt->rt_unit_getc); };
    em8(c, 0x29); em16(c, 0x00FF);
    em8(c, 0xC9); em16(c, 0x0020); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x000D); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x000A); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x002C); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x002D);          /* '-' */
    p1 = br_begin(c, 0xD0);
    op_lda_imm(c, 1); op_sta_dp(c, DP_NEG);
    { op_jsr(c, c->rt->rt_unit_getc); };
    em8(c, 0x29); em16(c, 0x00FF);
    p2 = br_begin(c, 0x80);
    br_end(c, p1);
    em8(c, 0xC9); em16(c, 0x002B);          /* '+' */
    p1 = br_begin(c, 0xD0);
    { op_jsr(c, c->rt->rt_unit_getc); };
    em8(c, 0x29); em16(c, 0x00FF);
    br_end(c, p1);
    br_end(c, p2);

    p3 = pc_now(c);
    em8(c, 0x38); em8(c, 0xE9); em16(c, 0x0030);
    p1 = br_begin(c, 0x90);                 /* BCC done (< '0') */
    em8(c, 0xC9); em16(c, 10);
    p4 = br_begin(c, 0xB0);                 /* BCS done (> '9') */
    op_sta_dp(c, DP_T1);
    op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO);
    op_stz_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_mul32, MATH_ROM_VEC_MUL32);
    em8(c, 0x18);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x65); em8(c, DP_T1); op_sta_dp(c, DP_A32_LO);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x69); em16(c, 0);    op_sta_dp(c, DP_A32_HI);
    { op_jsr(c, c->rt->rt_unit_getc); };
    em8(c, 0x29); em16(c, 0x00FF);
    br_back(c, 0x80, p3);
    br_end(c, p1); br_end(c, p4);
    op_lda_dp(c, DP_NEG);
    p1 = br_begin(c, 0xF0);
    op_call_math(c, c->rt->rt_neg32_a, MATH_ROM_VEC_NEG32);
    br_end(c, p1);
    op_rts(c);

    /* ---- rt_read_i32_w: formatted Iw read (width DP_FWID) via rt_line_getc ---- */
    c->rt->rt_read_i32_w = pc_now(c);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_stz_dp(c, DP_NEG);
    p_loop = pc_now(c);
    op_lda_dp(c, DP_FWID);
    p1 = br_begin(c, 0xF0);
    em8(c, 0xC6); em8(c, DP_FWID);
    op_jsr(c, c->rt->rt_line_getc);
    em8(c, 0xC9); em16(c, 0x0020); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x002B); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x002D);
    p2 = br_begin(c, 0xD0);
    op_lda_imm(c, 1); op_sta_dp(c, DP_NEG);
    br_back(c, 0x80, p_loop);
    br_end(c, p2);
    em8(c, 0x38); em8(c, 0xE9); em16(c, 0x0030);
    br_back(c, 0x90, p_loop);
    em8(c, 0xC9); em16(c, 10);
    br_back(c, 0xB0, p_loop);
    op_sta_dp(c, DP_T1);
    op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO);
    op_stz_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_mul32, MATH_ROM_VEC_MUL32);
    em8(c, 0x18);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x65); em8(c, DP_T1); op_sta_dp(c, DP_A32_LO);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x69); em16(c, 0);    op_sta_dp(c, DP_A32_HI);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);
    op_lda_dp(c, DP_NEG);
    p1 = br_begin(c, 0xF0);
    op_call_math(c, c->rt->rt_neg32_a, MATH_ROM_VEC_NEG32);
    br_end(c, p1);
    op_rts(c);
}

/* =========================================================================
 * 3. IEEE-754 Conversions & Comparisons: i32_to_f32, f32_to_i32, fcmp
 * ========================================================================= */
#ifndef FORT_ON_FUZIX
static void emit_f32_conv_cmp(Num32Ctx *c) {
    uint16_t p_loop, p1, p2, p3;

    /* ---- rt_i32_to_f32: signed A32 -> IEEE-754 A32 ---- */
    c->rt->rt_i32_to_f32 = pc_now(c);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x05); em8(c, DP_A32_HI);
    p1 = br_begin(c, 0xD0);
    op_rts(c);
    br_end(c, p1);

    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x8000);
    op_sta_dp(c, DP_FSGN);
    p1 = br_begin(c, 0xF0);
    op_jsr(c, c->rt->rt_neg32_a);
    br_end(c, p1);

    op_lda_imm(c, 150);                     /* 127 + 23 */
    op_sta_dp(c, DP_FEXP_A);

    /* Shift right while A32_HI >= 0x0100 */
    p_loop = pc_now(c);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0xC9); em16(c, 0x0100);
    p1 = br_begin(c, 0x90);                 /* BCC check_left */
    em8(c, 0x46); em8(c, DP_A32_HI);
    em8(c, 0x66); em8(c, DP_A32_LO);
    em8(c, 0xE6); em8(c, DP_FEXP_A);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);

    /* Shift left while A32_HI < 0x0080 */
    p_loop = pc_now(c);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0xC9); em16(c, 0x0080);
    p1 = br_begin(c, 0xB0);                 /* BCS pack */
    em8(c, 0x06); em8(c, DP_A32_LO);
    em8(c, 0x26); em8(c, DP_A32_HI);
    em8(c, 0xC6); em8(c, DP_FEXP_A);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);

    /* Pack: A32_HI = (A32_HI & 0x007F) | (FEXP_A << 7) | FSGN */
    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x05); em8(c, DP_FSGN);
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x007F);
    em8(c, 0x05); em8(c, DP_T0);
    op_sta_dp(c, DP_A32_HI);
    op_rts(c);

    /* ---- rt_f32_to_i32: IEEE-754 A32 -> signed A32 (trunc toward zero) ---- */
    c->rt->rt_f32_to_i32 = pc_now(c);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x8000);
    op_sta_dp(c, DP_FSGN);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF);
    op_sta_dp(c, DP_FEXP_A);
    em8(c, 0xC9); em16(c, 127);
    p1 = br_begin(c, 0xB0);                 /* BCS ge_one */
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x007F);
    em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_A32_HI);

    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0xC9); em16(c, 150);
    p1 = br_begin(c, 0xB0);                 /* BCS shift_left */
    /* Shift right by 150 - E */
    em8(c, 0x38);
    op_lda_imm(c, 150);
    em8(c, 0xE5); em8(c, DP_FEXP_A);
    op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    em8(c, 0x46); em8(c, DP_A32_HI);
    em8(c, 0x66); em8(c, DP_A32_LO);
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);
    p2 = br_begin(c, 0x80);
    br_end(c, p1);
    /* Shift left by min(E - 150, 7) */
    em8(c, 0x38);
    em8(c, 0xE9); em16(c, 150);
    p3 = br_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 8);
    p1 = br_begin(c, 0x90);
    op_lda_imm(c, 7);
    br_end(c, p1);
    op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    em8(c, 0x06); em8(c, DP_A32_LO);
    em8(c, 0x26); em8(c, DP_A32_HI);
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);
    br_end(c, p3);
    br_end(c, p2);

    op_lda_dp(c, DP_FSGN);
    p1 = br_begin(c, 0xF0);
    op_jsr(c, c->rt->rt_neg32_a);
    br_end(c, p1);
    op_rts(c);

    /* ---- rt_fcmp: IEEE-754 A32 vs B32 -> A = -1, 0, +1 ---- */
    c->rt->rt_fcmp = pc_now(c);
    /* Normalize -0.0 to +0.0 */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_A32_LO);
    p1 = br_begin(c, 0xD0); op_stz_dp(c, DP_A32_HI); br_end(c, p1);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_B32_LO);
    p1 = br_begin(c, 0xD0); op_stz_dp(c, DP_B32_HI); br_end(c, p1);
    /* Convert negative sign-magnitude to ordered two's-complement-like key */
    op_lda_dp(c, DP_A32_HI);
    p1 = br_begin(c, 0x10);
    em8(c, 0x49); em16(c, 0x7FFF); op_sta_dp(c, DP_A32_HI);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x49); em16(c, 0xFFFF); op_sta_dp(c, DP_A32_LO);
    br_end(c, p1);
    op_lda_dp(c, DP_B32_HI);
    p1 = br_begin(c, 0x10);
    em8(c, 0x49); em16(c, 0x7FFF); op_sta_dp(c, DP_B32_HI);
    op_lda_dp(c, DP_B32_LO); em8(c, 0x49); em16(c, 0xFFFF); op_sta_dp(c, DP_B32_LO);
    br_end(c, p1);
    op_jmp(c, c->rt->rt_cmp32);
}

/* =========================================================================
 * 4. IEEE-754 Add/Sub: rt_fsub, rt_fadd
 * ========================================================================= */
static void emit_f32_addsub(Num32Ctx *c) {
    uint16_t p_loop, p1, p2, p3, j_ret_a, j_sub, j_norm_done, j_pack;

    if (c->rt->rt_fadd != 0 && c->rt->rt_fsub != 0) {
        return;
    }
    if (c->rt->rt_fadd != 0 && c->rt->rt_fsub == 0) {
        c->rt->rt_fsub = pc_now(c);
        op_lda_dp(c, DP_B32_HI);
        em8(c, 0x49); em16(c, 0x8000);
        op_sta_dp(c, DP_B32_HI);
        op_jmp(c, c->rt->rt_fadd);
        return;
    }

    c->rt->rt_fsub = pc_now(c);
    op_lda_dp(c, DP_B32_HI);
    em8(c, 0x49); em16(c, 0x8000);
    op_sta_dp(c, DP_B32_HI);

    c->rt->rt_fadd = pc_now(c);
    /* If A == 0 -> return B */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_A32_LO);
    p1 = br_begin(c, 0xD0);
    op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_A32_LO);
    op_lda_dp(c, DP_B32_HI); op_sta_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    /* If B == 0 -> return A */
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_B32_LO);
    p1 = br_begin(c, 0xD0);
    op_rts(c);
    br_end(c, p1);

    /* Ensure |A| >= |B| (compare 31-bit magnitudes); swap if |A| < |B| */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x7FFF); op_sta_dp(c, DP_T1);
    em8(c, 0x38);
    op_lda_dp(c, DP_A32_LO); em8(c, 0xE5); em8(c, DP_B32_LO);
    op_lda_dp(c, DP_T0);     em8(c, 0xE5); em8(c, DP_T1);
    p1 = br_begin(c, 0xB0);                 /* BCS no_swap (|A| >= |B|) */
    op_lda_dp(c, DP_A32_LO); em8(c, 0xAA); op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_A32_LO); em8(c, 0x86); em8(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); em8(c, 0xAA); op_lda_dp(c, DP_B32_HI); op_sta_dp(c, DP_A32_HI); em8(c, 0x86); em8(c, DP_B32_HI);
    br_end(c, p1);

    /* Unpack A (dominant) and B */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x8000); op_sta_dp(c, DP_FSGN_A);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x8000); op_sta_dp(c, DP_FSGN_B);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF); op_sta_dp(c, DP_FEXP_A);
    op_lda_dp(c, DP_B32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF); op_sta_dp(c, DP_FEXP_B);

    /* diff = FEXP_A - FEXP_B; if diff >= 26 return A */
    em8(c, 0x38);
    op_lda_dp(c, DP_FEXP_A); em8(c, 0xE5); em8(c, DP_FEXP_B);
    op_sta_dp(c, DP_FCNT);
    em8(c, 0xC9); em16(c, 26);
    j_ret_a = lbr_begin(c, 0xB0);           /* BCS ret_a */

    /* Build mantissas with 2 guard bits (implicit 1 at bit 25 = 0x0200 in HI) */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_FMAN_AL);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x007F); em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_FMAN_AH);
    em8(c, 0x06); em8(c, DP_FMAN_AL); em8(c, 0x26); em8(c, DP_FMAN_AH);
    em8(c, 0x06); em8(c, DP_FMAN_AL); em8(c, 0x26); em8(c, DP_FMAN_AH);

    op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_FMAN_BL);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x007F); em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_FMAN_BH);
    em8(c, 0x06); em8(c, DP_FMAN_BL); em8(c, 0x26); em8(c, DP_FMAN_BH);
    em8(c, 0x06); em8(c, DP_FMAN_BL); em8(c, 0x26); em8(c, DP_FMAN_BH);

    /* Align FMAN_B right by FCNT */
    op_lda_dp(c, DP_FCNT);
    p1 = br_begin(c, 0xF0);
    p_loop = pc_now(c);
    em8(c, 0x46); em8(c, DP_FMAN_BH);
    em8(c, 0x66); em8(c, DP_FMAN_BL);
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);
    br_end(c, p1);

    /* Same sign -> add; opposite sign -> subtract */
    op_lda_dp(c, DP_FSGN_A); em8(c, 0xC5); em8(c, DP_FSGN_B);
    j_sub = lbr_begin(c, 0xD0);

    em8(c, 0x18);
    op_lda_dp(c, DP_FMAN_AL); em8(c, 0x65); em8(c, DP_FMAN_BL); op_sta_dp(c, DP_FMAN_AL);
    op_lda_dp(c, DP_FMAN_AH); em8(c, 0x65); em8(c, DP_FMAN_BH); op_sta_dp(c, DP_FMAN_AH);
    em8(c, 0xC9); em16(c, 0x0400);
    p1 = br_begin(c, 0x90);
    em8(c, 0x46); em8(c, DP_FMAN_AH); em8(c, 0x66); em8(c, DP_FMAN_AL);
    em8(c, 0xE6); em8(c, DP_FEXP_A);
    br_end(c, p1);
    j_norm_done = jmp_begin(c);

    /* Opposite sign: FMAN_A -= FMAN_B */
    jmp_end(c, j_sub);
    em8(c, 0x38);
    op_lda_dp(c, DP_FMAN_AL); em8(c, 0xE5); em8(c, DP_FMAN_BL); op_sta_dp(c, DP_FMAN_AL);
    op_lda_dp(c, DP_FMAN_AH); em8(c, 0xE5); em8(c, DP_FMAN_BH); op_sta_dp(c, DP_FMAN_AH);
    em8(c, 0x05); em8(c, DP_FMAN_AL);
    p1 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    p_loop = pc_now(c);
    op_lda_dp(c, DP_FMAN_AH);
    em8(c, 0xC9); em16(c, 0x0200);
    p2 = br_begin(c, 0xB0);
    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0xC9); em16(c, 2);
    p3 = br_begin(c, 0x90);                 /* underflow -> 0 */
    em8(c, 0x06); em8(c, DP_FMAN_AL); em8(c, 0x26); em8(c, DP_FMAN_AH);
    em8(c, 0xC6); em8(c, DP_FEXP_A);
    br_back(c, 0x80, p_loop);
    br_end(c, p3);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p2);

    /* Round (+2) and shift right 2 guard bits */
    jmp_end(c, j_norm_done);
    em8(c, 0x18);
    op_lda_dp(c, DP_FMAN_AL); em8(c, 0x69); em16(c, 2); op_sta_dp(c, DP_FMAN_AL);
    op_lda_dp(c, DP_FMAN_AH); em8(c, 0x69); em16(c, 0); op_sta_dp(c, DP_FMAN_AH);
    em8(c, 0xC9); em16(c, 0x0400);
    p1 = br_begin(c, 0x90);
    em8(c, 0x46); em8(c, DP_FMAN_AH); em8(c, 0x66); em8(c, DP_FMAN_AL);
    em8(c, 0xE6); em8(c, DP_FEXP_A);
    br_end(c, p1);
    em8(c, 0x46); em8(c, DP_FMAN_AH); em8(c, 0x66); em8(c, DP_FMAN_AL);
    em8(c, 0x46); em8(c, DP_FMAN_AH); em8(c, 0x66); em8(c, DP_FMAN_AL);

    /* Overflow check (FEXP_A >= 255) */
    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0xC9); em16(c, 255);
    p1 = br_begin(c, 0x90);
    op_stz_dp(c, DP_A32_LO);
    op_lda_imm(c, 0x7F80); em8(c, 0x05); em8(c, DP_FSGN_A); op_sta_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    /* Pack */
    j_pack = pc_now(c); (void)j_pack;
    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x05); em8(c, DP_FSGN_A);
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_FMAN_AH); em8(c, 0x29); em16(c, 0x007F);
    em8(c, 0x05); em8(c, DP_T0); op_sta_dp(c, DP_A32_HI);
    op_lda_dp(c, DP_FMAN_AL); op_sta_dp(c, DP_A32_LO);
    jmp_end(c, j_ret_a);
    op_rts(c);
}

/* =========================================================================
 * 5. IEEE-754 Mul & Div: rt_fmul, rt_fdiv
 * ========================================================================= */
static void emit_f32_muldiv(Num32Ctx *c) {
    uint16_t p_loop, p1, p2;

    /* ---- rt_fmul: IEEE-754 A32 * B32 -> A32 (preserves C32, D32, DP_NEG) ---- */
    if (c->rt->rt_fmul == 0) {
    c->rt->rt_fmul = pc_now(c);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_A32_LO);
    p1 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI); op_rts(c);
    br_end(c, p1);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_B32_LO);
    p1 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI); op_rts(c);
    br_end(c, p1);

    op_lda_dp(c, DP_A32_HI); em8(c, 0x45); em8(c, DP_B32_HI);
    em8(c, 0x29); em16(c, 0x8000); op_sta_dp(c, DP_FSGN);

    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF); op_sta_dp(c, DP_FEXP_A);

    op_lda_dp(c, DP_B32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF);
    em8(c, 0x18); em8(c, 0x65); em8(c, DP_FEXP_A);
    em8(c, 0x38); em8(c, 0xE9); em16(c, 127);
    op_sta_dp(c, DP_FEXP_A);

    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_FMAN_AL);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x007F); em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_FMAN_AH);
    op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_FMAN_BL);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x007F); em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_FMAN_BH);

    /* 24x24 -> 40-bit top product in (FP2, FP1, FP0) */
    op_stz_dp(c, DP_FP0); op_stz_dp(c, DP_FP1); op_stz_dp(c, DP_FP2);
    op_lda_imm(c, 24); op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    em8(c, 0x46); em8(c, DP_FMAN_BH); em8(c, 0x66); em8(c, DP_FMAN_BL);
    p1 = br_begin(c, 0x90);
    em8(c, 0x18);
    op_lda_dp(c, DP_FP1); em8(c, 0x65); em8(c, DP_FMAN_AL); op_sta_dp(c, DP_FP1);
    op_lda_dp(c, DP_FP2); em8(c, 0x65); em8(c, DP_FMAN_AH); op_sta_dp(c, DP_FP2);
    br_end(c, p1);
    em8(c, 0x46); em8(c, DP_FP2); em8(c, 0x66); em8(c, DP_FP1); em8(c, 0x66); em8(c, DP_FP0);
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);

    /* Normalize: if FP2 >= 0x0080 -> INC exp; else shift (FP2,FP1,FP0) left 1 */
    op_lda_dp(c, DP_FP2);
    em8(c, 0xC9); em16(c, 0x0080);
    p1 = br_begin(c, 0x90);
    em8(c, 0xE6); em8(c, DP_FEXP_A);
    p2 = br_begin(c, 0x80);
    br_end(c, p1);
    em8(c, 0x06); em8(c, DP_FP0); em8(c, 0x26); em8(c, DP_FP1); em8(c, 0x26); em8(c, DP_FP2);
    br_end(c, p2);

    /* Round using bit 15 of FP0 */
    em8(c, 0x06); em8(c, DP_FP0);
    p1 = br_begin(c, 0x90);
    em8(c, 0x18);
    op_lda_dp(c, DP_FP1); em8(c, 0x69); em16(c, 1); op_sta_dp(c, DP_FP1);
    op_lda_dp(c, DP_FP2); em8(c, 0x69); em16(c, 0); op_sta_dp(c, DP_FP2);
    em8(c, 0xC9); em16(c, 0x0100);
    p2 = br_begin(c, 0x90);
    em8(c, 0x46); em8(c, DP_FP2); em8(c, 0x66); em8(c, DP_FP1);
    em8(c, 0xE6); em8(c, DP_FEXP_A);
    br_end(c, p2);
    br_end(c, p1);

    /* Underflow / overflow check */
    op_lda_dp(c, DP_FEXP_A);
    p1 = br_begin(c, 0xF0);                 /* == 0 */
    p2 = br_begin(c, 0x30);                 /* < 0 */
    em8(c, 0xC9); em16(c, 255);
    {
        uint16_t b_ok = br_begin(c, 0x90);
        op_stz_dp(c, DP_A32_LO);
        op_lda_imm(c, 0x7F80); em8(c, 0x05); em8(c, DP_FSGN); op_sta_dp(c, DP_A32_HI);
        op_rts(c);
        br_end(c, b_ok);
    }
    /* Pack */
    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x05); em8(c, DP_FSGN);
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_FP2); em8(c, 0x29); em16(c, 0x007F);
    em8(c, 0x05); em8(c, DP_T0); op_sta_dp(c, DP_A32_HI);
    op_lda_dp(c, DP_FP1); op_sta_dp(c, DP_A32_LO);
    op_rts(c);
    br_end(c, p1); br_end(c, p2);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);

    }

    /* ---- rt_fdiv: IEEE-754 A32 / B32 -> A32 (preserves C32, D32, DP_NEG) ---- */
    if (c->rt->rt_fdiv == 0) {
    c->rt->rt_fdiv = pc_now(c);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x45); em8(c, DP_B32_HI);
    em8(c, 0x29); em16(c, 0x8000); op_sta_dp(c, DP_FSGN);

    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_A32_LO);
    p1 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI); op_rts(c);
    br_end(c, p1);

    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x7FFF); em8(c, 0x05); em8(c, DP_B32_LO);
    p1 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_A32_LO);
    op_lda_imm(c, 0x7F80); em8(c, 0x05); em8(c, DP_FSGN); op_sta_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF); op_sta_dp(c, DP_FEXP_A);

    op_lda_dp(c, DP_B32_HI);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x29); em16(c, 0x00FF); op_sta_dp(c, DP_FEXP_B);

    em8(c, 0x38);
    op_lda_dp(c, DP_FEXP_A); em8(c, 0xE5); em8(c, DP_FEXP_B);
    em8(c, 0x18); em8(c, 0x69); em16(c, 127);
    op_sta_dp(c, DP_FEXP_A);

    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_FMAN_AL);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x007F); em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_FMAN_AH);
    op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_FMAN_BL);
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x007F); em8(c, 0x09); em16(c, 0x0080);
    op_sta_dp(c, DP_FMAN_BH);

    /* If FMAN_A < FMAN_B: shift FMAN_A left 1 and DEC exp */
    em8(c, 0x38);
    op_lda_dp(c, DP_FMAN_AL); em8(c, 0xE5); em8(c, DP_FMAN_BL);
    op_lda_dp(c, DP_FMAN_AH); em8(c, 0xE5); em8(c, DP_FMAN_BH);
    p1 = br_begin(c, 0xB0);
    em8(c, 0x06); em8(c, DP_FMAN_AL); em8(c, 0x26); em8(c, DP_FMAN_AH);
    em8(c, 0xC6); em8(c, DP_FEXP_A);
    br_end(c, p1);

    /* 25-bit restoring division into (FP1, FP0) */
    op_stz_dp(c, DP_FP0); op_stz_dp(c, DP_FP1);
    op_lda_imm(c, 25); op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    em8(c, 0x06); em8(c, DP_FP0); em8(c, 0x26); em8(c, DP_FP1);
    em8(c, 0x38);
    op_lda_dp(c, DP_FMAN_AL); em8(c, 0xE5); em8(c, DP_FMAN_BL); em8(c, 0xAA);
    op_lda_dp(c, DP_FMAN_AH); em8(c, 0xE5); em8(c, DP_FMAN_BH);
    p1 = br_begin(c, 0x90);
    op_sta_dp(c, DP_FMAN_AH);
    em8(c, 0x86); em8(c, DP_FMAN_AL);
    em8(c, 0xE6); em8(c, DP_FP0);
    br_end(c, p1);
    em8(c, 0x06); em8(c, DP_FMAN_AL); em8(c, 0x26); em8(c, DP_FMAN_AH);
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);

    /* Round (+1) and shift right 1 bit */
    em8(c, 0x18);
    op_lda_dp(c, DP_FP0); em8(c, 0x69); em16(c, 1); op_sta_dp(c, DP_FP0);
    op_lda_dp(c, DP_FP1); em8(c, 0x69); em16(c, 0); op_sta_dp(c, DP_FP1);
    em8(c, 0x46); em8(c, DP_FP1); em8(c, 0x66); em8(c, DP_FP0);
    op_lda_dp(c, DP_FP1);
    em8(c, 0xC9); em16(c, 0x0100);
    p1 = br_begin(c, 0x90);
    em8(c, 0x46); em8(c, DP_FP1); em8(c, 0x66); em8(c, DP_FP0);
    em8(c, 0xE6); em8(c, DP_FEXP_A);
    br_end(c, p1);

    /* Underflow / overflow check */
    op_lda_dp(c, DP_FEXP_A);
    p1 = br_begin(c, 0xF0);
    p2 = br_begin(c, 0x30);
    em8(c, 0xC9); em16(c, 255);
    {
        uint16_t b_ok = br_begin(c, 0x90);
        op_stz_dp(c, DP_A32_LO);
        op_lda_imm(c, 0x7F80); em8(c, 0x05); em8(c, DP_FSGN); op_sta_dp(c, DP_A32_HI);
        op_rts(c);
        br_end(c, b_ok);
    }
    op_lda_dp(c, DP_FEXP_A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x05); em8(c, DP_FSGN);
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_FP1); em8(c, 0x29); em16(c, 0x007F);
    em8(c, 0x05); em8(c, DP_T0); op_sta_dp(c, DP_A32_HI);
    op_lda_dp(c, DP_FP0); op_sta_dp(c, DP_A32_LO);
    op_rts(c);
    br_end(c, p1); br_end(c, p2);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    }
}

/* =========================================================================
 * 6. IEEE-754 SQRT & Float**Int: rt_fsqrt, rt_fpow_i
 * ========================================================================= */
static void emit_f32_sqrt_pow(Num32Ctx *c) {
    uint16_t p_loop, p1, p2;

    /* ---- rt_fsqrt: SQRT(A32) -> A32 (5 Newton-Raphson iterations) ---- */
    if (c->rt->rt_fsqrt == 0) {
    c->rt->rt_fsqrt = pc_now(c);
    op_lda_dp(c, DP_A32_HI);
    p1 = br_begin(c, 0x10);                 /* BPL non_neg */
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI); op_rts(c);
    br_end(c, p1);
    em8(c, 0x05); em8(c, DP_A32_LO);
    p1 = br_begin(c, 0xD0);
    op_rts(c);
    br_end(c, p1);

    /* Save S in C32, initial guess D32 = (S >> 1) + 0x1FC00000 */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_C32_LO); op_sta_dp(c, DP_D32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_C32_HI); op_sta_dp(c, DP_D32_HI);
    em8(c, 0x46); em8(c, DP_D32_HI); em8(c, 0x66); em8(c, DP_D32_LO);
    em8(c, 0x18);
    op_lda_dp(c, DP_D32_HI); em8(c, 0x69); em16(c, 0x1FC0); op_sta_dp(c, DP_D32_HI);

    op_lda_imm(c, 5); op_sta_dp(c, DP_NEG); /* reuse DP_NEG as iter counter */
    p_loop = pc_now(c);
    op_lda_dp(c, DP_C32_LO); op_sta_dp(c, DP_A32_LO);
    op_lda_dp(c, DP_C32_HI); op_sta_dp(c, DP_A32_HI);
    op_lda_dp(c, DP_D32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_D32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fdiv);
    op_lda_dp(c, DP_D32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_D32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fadd);
    /* Multiply positive A32 by 0.5: subtract 0x0080 from A32_HI */
    em8(c, 0x38);
    op_lda_dp(c, DP_A32_HI); em8(c, 0xE9); em16(c, 0x0080);
    op_sta_dp(c, DP_A32_HI); op_sta_dp(c, DP_D32_HI);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_D32_LO);
    em8(c, 0xC6); em8(c, DP_NEG);
    br_back(c, 0xD0, p_loop);
    op_rts(c);

    }

    /* ---- rt_fpow_i: IEEE-754 A32 ** (signed int32 B32) -> A32 ---- */
    c->rt->rt_fpow_i = pc_now(c);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_C32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_C32_HI);
    op_lda_dp(c, DP_B32_LO); op_sta_dp(c, DP_D32_LO);
    op_lda_dp(c, DP_B32_HI); op_sta_dp(c, DP_D32_HI);
    op_stz_dp(c, DP_NEG);
    op_lda_dp(c, DP_D32_HI);
    p1 = br_begin(c, 0x10);
    op_lda_imm(c, 1); op_sta_dp(c, DP_NEG);
    em8(c, 0x38);
    op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_D32_LO); op_sta_dp(c, DP_D32_LO);
    op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_D32_HI); op_sta_dp(c, DP_D32_HI);
    br_end(c, p1);

    op_stz_dp(c, DP_A32_LO);
    op_lda_imm(c, 0x3F80); op_sta_dp(c, DP_A32_HI); /* 1.0f */

    p_loop = pc_now(c);
    op_lda_dp(c, DP_D32_LO); em8(c, 0x05); em8(c, DP_D32_HI);
    p1 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_D32_LO); em8(c, 0x29); em16(c, 1);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_C32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_C32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fmul);
    br_end(c, p2);
    em8(c, 0x46); em8(c, DP_D32_HI); em8(c, 0x66); em8(c, DP_D32_LO);
    op_lda_dp(c, DP_D32_LO); em8(c, 0x05); em8(c, DP_D32_HI);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x48);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x48);
    op_lda_dp(c, DP_C32_LO); op_sta_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_C32_HI); op_sta_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fmul);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_C32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_C32_HI);
    em8(c, 0x68); op_sta_dp(c, DP_A32_HI);
    em8(c, 0x68); op_sta_dp(c, DP_A32_LO);
    br_end(c, p2);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);

    op_lda_dp(c, DP_NEG);
    p1 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_stz_dp(c, DP_A32_LO); op_lda_imm(c, 0x3F80); op_sta_dp(c, DP_A32_HI);
    op_jsr(c, c->rt->rt_fdiv);
    br_end(c, p1);
    op_rts(c);
}

/* =========================================================================
 * 7. Float Output (Fw.d + List-Directed) & Input (READ * + Fw.d)
 * ========================================================================= */
#endif /* !FORT_ON_FUZIX */

static void emit_f32_print(Num32Ctx *c) {
    uint16_t p_loop, p1, p2, p3;

    /* ---- rt_print_f32_w: print A32 in Fw.d (DP_FWID = w, DP_FDEC = d; w=0 -> list) ---- */
    uint16_t j_spec_pad = 0;
    c->rt->rt_print_f32_w = pc_now(c);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x8000); op_sta_dp(c, DP_NEG);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); op_sta_dp(c, DP_A32_HI);

    /* IEEE-754 Inf / NaN check (exp == 255 -> (A32_HI & 0x7F80) == 0x7F80) */
    em8(c, 0x29); em16(c, 0x7F80);
    em8(c, 0xC9); em16(c, 0x7F80);
    {
        uint16_t b_fin = br_begin(c, 0xD0); /* BNE finite */
        op_lda_imm(c, 3); op_sta_dp(c, DP_FBUF_LEN);
        op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x007F);
        em8(c, 0x05); em8(c, DP_A32_LO);
        p1 = br_begin(c, 0xF0);             /* BEQ is_inf */
        /* NaN (reversed: N, a, N) */
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x4E); em8(c, 0x8D); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xA9); em8(c, 0x61); em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 1u));
        em8(c, 0xA9); em8(c, 0x4E); em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 2u));
        em8(c, 0xC2); em8(c, 0x20);
        p2 = br_begin(c, 0x80);
        br_end(c, p1);
        /* Inf (reversed: f, n, I, optional -) */
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x66); em8(c, 0x8D); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xA9); em8(c, 0x6E); em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 1u));
        em8(c, 0xA9); em8(c, 0x49); em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 2u));
        em8(c, 0xC2); em8(c, 0x20);
        op_lda_dp(c, DP_NEG);
        p3 = br_begin(c, 0xF0);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x2D); em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 3u));
        em8(c, 0xC2); em8(c, 0x20);
        em8(c, 0xE6); em8(c, DP_FBUF_LEN);
        br_end(c, p3);
        br_end(c, p2);
        j_spec_pad = jmp_begin(c);
        br_end(c, b_fin);
    }

    /* Multiply |A32| by 10.0^d */
    op_lda_dp(c, DP_FDEC); op_sta_dp(c, DP_C32_LO);
    p1 = br_begin(c, 0xF0);
    p_loop = pc_now(c);
    op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x4120); op_sta_dp(c, DP_B32_HI); /* 10.0f */
    op_call_math(c, c->rt->rt_fmul, MATH_ROM_VEC_FMUL);
    em8(c, 0xC6); em8(c, DP_C32_LO);
    br_back(c, 0xD0, p_loop);
    br_end(c, p1);

    /* Round (+0.5f) and convert to 32-bit int */
    op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x3F00); op_sta_dp(c, DP_B32_HI); /* 0.5f */
    op_call_math(c, c->rt->rt_fadd, MATH_ROM_VEC_FADD);
    op_call_math(c, c->rt->rt_f32_to_i32, MATH_ROM_VEC_F2I);

    /* If scaled value == 0, suppress '-' sign */
    op_lda_dp(c, DP_A32_LO); em8(c, 0x05); em8(c, DP_A32_HI);
    p1 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_NEG);
    br_end(c, p1);

    /* Build reversed string in str_tmp_addr: d frac digits, '.', integer digits, optional '-' */
    op_stz_dp(c, DP_FBUF_LEN);
    op_lda_dp(c, DP_FDEC); op_sta_dp(c, DP_C32_LO);
    p1 = br_begin(c, 0xF0);
    p_loop = pc_now(c);
    op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO); op_stz_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_divmod32, MATH_ROM_VEC_DIVMOD);
    op_lda_dp(c, DP_R32_LO); em8(c, 0x18); em8(c, 0x69); em16(c, 0x0030);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);
    em8(c, 0xC6); em8(c, DP_C32_LO);
    br_back(c, 0xD0, p_loop);
    br_end(c, p1);

    /* Emit '.' */
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xA9); em8(c, 0x2E);             /* '.' */
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);

    /* Integer part digits (at least 1 digit) */
    p_loop = pc_now(c);
    op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO); op_stz_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_divmod32, MATH_ROM_VEC_DIVMOD);
    op_lda_dp(c, DP_R32_LO); em8(c, 0x18); em8(c, 0x69); em16(c, 0x0030);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x05); em8(c, DP_A32_HI);
    br_back(c, 0xD0, p_loop);

    op_lda_dp(c, DP_NEG);
    p1 = br_begin(c, 0xF0);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xA9); em8(c, 0x2D);             /* '-' */
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);
    br_end(c, p1);

    /* Width / padding */
    jmp_end(c, j_spec_pad);
    op_lda_dp(c, DP_FWID);
    p1 = br_begin(c, 0xD0);                 /* BNE formatted */
    op_lda_imm(c, 0x0020);                  /* list-directed leading space */
    { op_jsr(c, c->rt->rt_unit_putc); };
    p2 = br_begin(c, 0x80);
    br_end(c, p1);
    em8(c, 0x38); em8(c, 0xE5); em8(c, DP_FBUF_LEN);
    p3 = br_begin(c, 0xB0);                 /* BCS fits */
    op_lda_dp(c, DP_FWID); op_sta_dp(c, DP_FCNT);
    p_loop = pc_now(c);
    op_lda_imm(c, 0x002A); { op_jsr(c, c->rt->rt_unit_putc); };
    em8(c, 0xC6); em8(c, DP_FCNT);
    br_back(c, 0xD0, p_loop);
    op_rts(c);
    br_end(c, p3);
    op_sta_dp(c, DP_T0);
    op_jsr(c, c->rt->rt_print_spaces);
    br_end(c, p2);

    /* Emit reversed buffer */
    p_loop = pc_now(c);
    em8(c, 0xC6); em8(c, DP_FBUF_LEN);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0x29); em16(c, 0x00FF);
    { op_jsr(c, c->rt->rt_unit_putc); };
    op_lda_dp(c, DP_FBUF_LEN);
    br_back(c, 0xD0, p_loop);
    op_rts(c);

    /* ---- rt_print_e32_w: print A32 in Ew.d (DP_FWID = w, DP_FDEC = d) ---- */
    c->rt->rt_print_e32_w = pc_now(c);
    {
        uint16_t j_zero, p_norm_hi, p_norm_lo, b_done_hi, b_done_lo;
        uint16_t b_no_carry, b_d_zero, b_exp_pos, b_exp_done, p_div10, b_fits;

        /* IEEE-754 Inf / NaN: delegate to rt_print_f32_w (prints NaN / Inf / -Inf) */
        op_lda_dp(c, DP_A32_HI);
        em8(c, 0x29); em16(c, 0x7F80);
        em8(c, 0xC9); em16(c, 0x7F80);
        {
            uint16_t b_fin = br_begin(c, 0xD0); /* BNE finite */
            em8(c, 0x4C); em16(c, c->rt->rt_print_f32_w);
            br_end(c, b_fin);
        }

        op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x8000); op_sta_dp(c, DP_NEG);
        op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFF); op_sta_dp(c, DP_A32_HI);
        op_stz_dp(c, DP_FEXP_DEC);

        /* Check |A32| == 0.0 */
        op_lda_dp(c, DP_A32_LO); em8(c, 0x05); em8(c, DP_A32_HI);
        j_zero = lbr_begin(c, 0xF0);        /* BEQ is_zero */

        /* While |A32| >= 1.0f (0x3F800000): A32 /= 10.0f, exp++ */
        p_norm_hi = pc_now(c);
        op_lda_dp(c, DP_A32_LO); em8(c, 0x48);
        op_lda_dp(c, DP_A32_HI); em8(c, 0x48);
        op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x3F80); op_sta_dp(c, DP_B32_HI);
        op_call_math(c, c->rt->rt_fcmp, MATH_ROM_VEC_FCMP);
        em8(c, 0xAA);                       /* TAX (preserve cmp result) */
        em8(c, 0x68); op_sta_dp(c, DP_A32_HI);
        em8(c, 0x68); op_sta_dp(c, DP_A32_LO);
        em8(c, 0x8A);                       /* TXA */
        b_done_hi = br_begin(c, 0x30);      /* BMI < 1.0f */
        op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x4120); op_sta_dp(c, DP_B32_HI); /* 10.0f */
        op_call_math(c, c->rt->rt_fdiv, MATH_ROM_VEC_FDIV);
        em8(c, 0xE6); em8(c, DP_FEXP_DEC);
        br_back(c, 0x80, p_norm_hi);
        br_end(c, b_done_hi);

        /* While |A32| < 0.1f (0x3DCCCCCD): A32 *= 10.0f, exp-- */
        p_norm_lo = pc_now(c);
        op_lda_dp(c, DP_A32_LO); em8(c, 0x48);
        op_lda_dp(c, DP_A32_HI); em8(c, 0x48);
        op_lda_imm(c, 0xCCCD); op_sta_dp(c, DP_B32_LO);
        op_lda_imm(c, 0x3DCC); op_sta_dp(c, DP_B32_HI);
        op_call_math(c, c->rt->rt_fcmp, MATH_ROM_VEC_FCMP);
        em8(c, 0xAA);
        em8(c, 0x68); op_sta_dp(c, DP_A32_HI);
        em8(c, 0x68); op_sta_dp(c, DP_A32_LO);
        em8(c, 0x8A);
        b_done_lo = br_begin(c, 0x10);      /* BPL >= 0.1f */
        op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x4120); op_sta_dp(c, DP_B32_HI); /* 10.0f */
        op_call_math(c, c->rt->rt_fmul, MATH_ROM_VEC_FMUL);
        em8(c, 0xC6); em8(c, DP_FEXP_DEC);
        br_back(c, 0x80, p_norm_lo);
        br_end(c, b_done_lo);

        /* Scale mantissa by 10^d and round (+0.5f) */
        op_lda_dp(c, DP_FDEC); op_sta_dp(c, DP_C32_LO);
        p1 = br_begin(c, 0xF0);
        p_loop = pc_now(c);
        op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x4120); op_sta_dp(c, DP_B32_HI);
        op_call_math(c, c->rt->rt_fmul, MATH_ROM_VEC_FMUL);
        em8(c, 0xC6); em8(c, DP_C32_LO);
        br_back(c, 0xD0, p_loop);
        br_end(c, p1);

        op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x3F00); op_sta_dp(c, DP_B32_HI); /* 0.5f */
        op_call_math(c, c->rt->rt_fadd, MATH_ROM_VEC_FADD);
        op_call_math(c, c->rt->rt_f32_to_i32, MATH_ROM_VEC_F2I);

        p2 = jmp_begin(c);
        jmp_end(c, j_zero);
        op_stz_dp(c, DP_NEG);
        op_stz_dp(c, DP_A32_LO);
        op_stz_dp(c, DP_A32_HI);
        jmp_end(c, p2);

        /* Reserve str_tmp[0..3] for reversed exponent (ones, tens, +/-, 'E') */
        op_lda_imm(c, 4); op_sta_dp(c, DP_FBUF_LEN);
        op_lda_dp(c, DP_FDEC); op_sta_dp(c, DP_C32_LO);
        p1 = br_begin(c, 0xF0);
        p_loop = pc_now(c);
        op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO); op_stz_dp(c, DP_B32_HI);
        op_call_math(c, c->rt->rt_divmod32, MATH_ROM_VEC_DIVMOD);
        op_lda_dp(c, DP_R32_LO); em8(c, 0x18); em8(c, 0x69); em16(c, 0x0030);
        em8(c, 0xA4); em8(c, DP_FBUF_LEN);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);
        em8(c, 0xE6); em8(c, DP_FBUF_LEN);
        em8(c, 0xC6); em8(c, DP_C32_LO);
        br_back(c, 0xD0, p_loop);
        br_end(c, p1);

        /* Handle rounding carry-over (M == 10^d -> 0.100..0 E+(exp+1)) */
        op_lda_dp(c, DP_A32_LO); em8(c, 0x05); em8(c, DP_A32_HI);
        b_no_carry = br_begin(c, 0xF0);
        em8(c, 0xE6); em8(c, DP_FEXP_DEC);
        op_lda_dp(c, DP_FDEC);
        b_d_zero = br_begin(c, 0xF0);
        op_lda_dp(c, DP_FBUF_LEN); em8(c, 0x3A); em8(c, 0xA8); /* DEC A ; TAY */
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x31);         /* '1' */
        em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);
        br_end(c, b_d_zero);
        br_end(c, b_no_carry);

        /* Emit '.', '0', and optional '-' */
        em8(c, 0xA4); em8(c, DP_FBUF_LEN);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x2E);         /* '.' */
        em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC8);
        em8(c, 0xA9); em8(c, 0x30);         /* '0' */
        em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);
        em8(c, 0xE6); em8(c, DP_FBUF_LEN);
        em8(c, 0xE6); em8(c, DP_FBUF_LEN);

        op_lda_dp(c, DP_NEG);
        p1 = br_begin(c, 0xF0);
        em8(c, 0xA4); em8(c, DP_FBUF_LEN);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x2D);         /* '-' */
        em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);
        em8(c, 0xE6); em8(c, DP_FBUF_LEN);
        br_end(c, p1);

        /* Fill str_tmp[0..3] with ones, tens, +/-, 'E' */
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x45);         /* 'E' */
        em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 3u));
        em8(c, 0xC2); em8(c, 0x20);

        op_lda_dp(c, DP_FEXP_DEC);
        b_exp_pos = br_begin(c, 0x10);      /* BPL exp >= 0 */
        em8(c, 0x49); em16(c, 0xFFFF); em8(c, 0x1A);
        op_sta_dp(c, DP_T1);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x2D);         /* '-' */
        em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 2u));
        em8(c, 0xC2); em8(c, 0x20);
        b_exp_done = br_begin(c, 0x80);
        br_end(c, b_exp_pos);
        op_sta_dp(c, DP_T1);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA9); em8(c, 0x2B);         /* '+' */
        em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 2u));
        em8(c, 0xC2); em8(c, 0x20);
        br_end(c, b_exp_done);

        /* DP_T1 = |exp| (0..38) -> tens in DP_T2, ones in DP_T1 */
        op_stz_dp(c, DP_T2);
        p_div10 = pc_now(c);
        op_lda_dp(c, DP_T1);
        em8(c, 0xC9); em16(c, 10);
        p1 = br_begin(c, 0x90);             /* BCC < 10 */
        em8(c, 0x38); em8(c, 0xE9); em16(c, 10);
        op_sta_dp(c, DP_T1);
        em8(c, 0xE6); em8(c, DP_T2);
        br_back(c, 0x80, p_div10);
        br_end(c, p1);

        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xA5); em8(c, DP_T2); em8(c, 0x18); em8(c, 0x69); em8(c, 0x30);
        em8(c, 0x8D); em16(c, (uint16_t)(c->rt->str_tmp_addr + 1u));
        em8(c, 0xA5); em8(c, DP_T1); em8(c, 0x18); em8(c, 0x69); em8(c, 0x30);
        em8(c, 0x8D); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);

        /* Width / padding check */
        op_lda_dp(c, DP_FWID);
        em8(c, 0x38); em8(c, 0xE5); em8(c, DP_FBUF_LEN);
        b_fits = br_begin(c, 0xB0);         /* BCS fits */
        op_lda_dp(c, DP_FWID); op_sta_dp(c, DP_FCNT);
        p_loop = pc_now(c);
        op_lda_imm(c, 0x002A); { op_jsr(c, c->rt->rt_unit_putc); };
        em8(c, 0xC6); em8(c, DP_FCNT);
        br_back(c, 0xD0, p_loop);
        op_rts(c);
        br_end(c, b_fits);
        op_sta_dp(c, DP_T0);
        op_jsr(c, c->rt->rt_print_spaces);

        /* Emit reversed buffer */
        p_loop = pc_now(c);
        em8(c, 0xC6); em8(c, DP_FBUF_LEN);
        em8(c, 0xA4); em8(c, DP_FBUF_LEN);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);
        em8(c, 0x29); em16(c, 0x00FF);
        { op_jsr(c, c->rt->rt_unit_putc); };
        op_lda_dp(c, DP_FBUF_LEN);
        br_back(c, 0xD0, p_loop);
        op_rts(c);
    }
}

static void emit_f32_read(Num32Ctx *c) {
    uint16_t p_parse, p_loop, p1, p2, p3, p4, j_exp, j_done;

    /* Helper: parse ASCII float in str_tmp_addr[0..DP_FBUF_LEN-1] into A32
     * DP_FMODE != 0 -> use implied DP_FDEC if no '.' seen */
    p_parse = pc_now(c);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_stz_dp(c, DP_NEG);                   /* number sign */
    op_stz_dp(c, DP_C32_LO);                /* index i */
    op_stz_dp(c, DP_C32_HI);                /* seen_dot flag */
    op_stz_dp(c, DP_D32_LO);                /* frac_digits */
    op_stz_dp(c, DP_D32_HI);                /* digit_count (cap at 8) */
    op_stz_dp(c, DP_T2);                    /* explicit exponent */

    /* Skip leading spaces */
    p_loop = pc_now(c);
    op_lda_dp(c, DP_C32_LO); em8(c, 0xC5); em8(c, DP_FBUF_LEN);
    j_done = lbr_begin(c, 0xB0);
    em8(c, 0xA8);                           /* TAY */
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0x29); em16(c, 0x00FF);
    em8(c, 0xC9); em16(c, 0x0020);
    p1 = br_begin(c, 0xD0);
    em8(c, 0xE6); em8(c, DP_C32_LO);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);

    /* Optional sign */
    em8(c, 0xC9); em16(c, 0x002D);
    p1 = br_begin(c, 0xD0);
    op_lda_imm(c, 1); op_sta_dp(c, DP_NEG);
    em8(c, 0xE6); em8(c, DP_C32_LO);
    p2 = br_begin(c, 0x80);
    br_end(c, p1);
    em8(c, 0xC9); em16(c, 0x002B);
    p1 = br_begin(c, 0xD0);
    em8(c, 0xE6); em8(c, DP_C32_LO);
    br_end(c, p1);
    br_end(c, p2);

    /* Mantissa loop */
    p_loop = pc_now(c);
    op_lda_dp(c, DP_C32_LO); em8(c, 0xC5); em8(c, DP_FBUF_LEN);
    p1 = br_begin(c, 0xB0);
    em8(c, 0xA8);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0x29); em16(c, 0x00FF);
    em8(c, 0xE6); em8(c, DP_C32_LO);
    em8(c, 0xC9); em16(c, 0x002E);          /* '.' */
    p2 = br_begin(c, 0xD0);
    op_lda_imm(c, 1); op_sta_dp(c, DP_C32_HI);
    br_back(c, 0x80, p_loop);
    br_end(c, p2);
    /* 'E'/'e'/'D'/'d' -> exponent */
    em8(c, 0xC9); em16(c, 0x0045); j_exp = lbr_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 0x0065); { uint16_t j2 = lbr_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 0x0044); { uint16_t j3 = lbr_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 0x0064); { uint16_t j4 = lbr_begin(c, 0xF0);
    em8(c, 0x38); em8(c, 0xE9); em16(c, 0x0030);
    p3 = br_begin(c, 0x90);
    em8(c, 0xC9); em16(c, 10);
    p4 = br_begin(c, 0xB0);
    op_sta_dp(c, DP_T1);
    op_lda_dp(c, DP_D32_HI); em8(c, 0xC9); em16(c, 8);
    {
        uint16_t b_cap = br_begin(c, 0xB0);
        op_lda_imm(c, 10); op_sta_dp(c, DP_B32_LO); op_stz_dp(c, DP_B32_HI);
        op_call_math(c, c->rt->rt_mul32, MATH_ROM_VEC_MUL32);
        em8(c, 0x18);
        op_lda_dp(c, DP_A32_LO); em8(c, 0x65); em8(c, DP_T1); op_sta_dp(c, DP_A32_LO);
        op_lda_dp(c, DP_A32_HI); em8(c, 0x69); em16(c, 0);    op_sta_dp(c, DP_A32_HI);
        em8(c, 0xE6); em8(c, DP_D32_HI);
        op_lda_dp(c, DP_C32_HI);
        {
            uint16_t b_nd = br_begin(c, 0xF0);
            em8(c, 0xE6); em8(c, DP_D32_LO);
            br_end(c, b_nd);
        }
        {
            uint16_t b_sk = br_begin(c, 0x80);
            br_end(c, b_cap);
            /* >8 digits before decimal: bump exponent instead */
            op_lda_dp(c, DP_C32_HI);
            {
                uint16_t b_af = br_begin(c, 0xD0);
                em8(c, 0xE6); em8(c, DP_T2);
                br_end(c, b_af);
            }
            br_end(c, b_sk);
        }
    }
    op_jmp(c, p_loop);
    br_end(c, p1); br_end(c, p3); br_end(c, p4);
    {
        uint16_t j_no_exp = jmp_begin(c);
        jmp_end(c, j_exp); jmp_end(c, j2); jmp_end(c, j3); jmp_end(c, j4);
        /* Parse signed exponent into DP_T3, add to DP_T2 */
        op_stz_dp(c, DP_T3);
        op_stz_dp(c, DP_T0);                /* exp sign */
        op_lda_dp(c, DP_C32_LO); em8(c, 0xC5); em8(c, DP_FBUF_LEN);
        p1 = br_begin(c, 0xB0);
        em8(c, 0xA8); em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20); em8(c, 0x29); em16(c, 0x00FF);
        em8(c, 0xC9); em16(c, 0x002D);
        p2 = br_begin(c, 0xD0);
        op_lda_imm(c, 1); op_sta_dp(c, DP_T0); em8(c, 0xE6); em8(c, DP_C32_LO);
        p3 = br_begin(c, 0x80);
        br_end(c, p2);
        em8(c, 0xC9); em16(c, 0x002B);
        p2 = br_begin(c, 0xD0);
        em8(c, 0xE6); em8(c, DP_C32_LO);
        br_end(c, p2); br_end(c, p3);
        p_loop = pc_now(c);
        op_lda_dp(c, DP_C32_LO); em8(c, 0xC5); em8(c, DP_FBUF_LEN);
        p2 = br_begin(c, 0xB0);
        em8(c, 0xA8); em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0xB9); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20); em8(c, 0x29); em16(c, 0x00FF);
        em8(c, 0xE6); em8(c, DP_C32_LO);
        em8(c, 0x38); em8(c, 0xE9); em16(c, 0x0030);
        p3 = br_begin(c, 0x90);
        em8(c, 0xC9); em16(c, 10);
        p4 = br_begin(c, 0xB0);
        op_sta_dp(c, DP_T1);
        /* T3 = T3 * 10 + T1 */
        op_lda_dp(c, DP_T3); em8(c, 0x0A); op_sta_dp(c, DP_FCNT);
        em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x18); em8(c, 0x65); em8(c, DP_FCNT);
        em8(c, 0x18); em8(c, 0x65); em8(c, DP_T1); op_sta_dp(c, DP_T3);
        br_back(c, 0x80, p_loop);
        br_end(c, p1); br_end(c, p2); br_end(c, p3); br_end(c, p4);
        op_lda_dp(c, DP_T0);
        p1 = br_begin(c, 0xF0);
        em8(c, 0x38); op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_T3); op_sta_dp(c, DP_T3);
        br_end(c, p1);
        em8(c, 0x18); op_lda_dp(c, DP_T2); em8(c, 0x65); em8(c, DP_T3); op_sta_dp(c, DP_T2);
        jmp_end(c, j_no_exp);
    }}}}

    /* Adjust exponent by frac_digits (or implied DP_FDEC if FMODE && !seen_dot) */
    op_lda_dp(c, DP_C32_HI);
    p1 = br_begin(c, 0xD0);                 /* seen_dot */
    op_lda_dp(c, DP_FMODE);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_FDEC); op_sta_dp(c, DP_D32_LO);
    br_end(c, p1); br_end(c, p2);

    em8(c, 0x38);
    op_lda_dp(c, DP_T2); em8(c, 0xE5); em8(c, DP_D32_LO);
    op_sta_dp(c, DP_T2);

    /* Convert mantissa int32 -> float32, scale by 10^T2 */
    op_call_math(c, c->rt->rt_i32_to_f32, MATH_ROM_VEC_I2F);
    op_lda_dp(c, DP_T2);
    p1 = br_begin(c, 0xF0);                 /* exp == 0 */
    p2 = br_begin(c, 0x30);                 /* exp < 0 */
    /* exp > 0: multiply by 10.0 */
    p_loop = pc_now(c);
    op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x4120); op_sta_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_fmul, MATH_ROM_VEC_FMUL);
    em8(c, 0xC6); em8(c, DP_T2);
    br_back(c, 0xD0, p_loop);
    p3 = br_begin(c, 0x80);
    br_end(c, p2);
    /* exp < 0: divide by 10.0 */
    em8(c, 0x38); op_lda_imm(c, 0); em8(c, 0xE5); em8(c, DP_T2); op_sta_dp(c, DP_T2);
    p_loop = pc_now(c);
    op_stz_dp(c, DP_B32_LO); op_lda_imm(c, 0x4120); op_sta_dp(c, DP_B32_HI);
    op_call_math(c, c->rt->rt_fdiv, MATH_ROM_VEC_FDIV);
    em8(c, 0xC6); em8(c, DP_T2);
    br_back(c, 0xD0, p_loop);
    br_end(c, p1); br_end(c, p3);

    /* Apply sign */
    op_lda_dp(c, DP_NEG);
    p1 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x05); em8(c, DP_A32_LO);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x09); em16(c, 0x8000); op_sta_dp(c, DP_A32_HI);
    br_end(c, p1); br_end(c, p2);
    jmp_end(c, j_done);
    op_rts(c);

    /* ---- rt_read_f32: list-directed REAL*4 from UART into A32 ---- */
    c->rt->rt_read_f32 = pc_now(c);
    op_stz_dp(c, DP_FBUF_LEN);
    op_stz_dp(c, DP_FMODE);
    p_loop = pc_now(c);
    { op_jsr(c, c->rt->rt_unit_getc); };
    em8(c, 0x29); em16(c, 0x00FF);
    em8(c, 0xC9); em16(c, 0x0020); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x000D); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x000A); br_back(c, 0xF0, p_loop);
    em8(c, 0xC9); em16(c, 0x002C); br_back(c, 0xF0, p_loop);

    p2 = pc_now(c);
    em8(c, 0xC9); em16(c, 0x0020); p1 = br_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 0x000D); p3 = br_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 0x000A); p4 = br_begin(c, 0xF0);
    em8(c, 0xC9); em16(c, 0x002C); { uint16_t b_cm = br_begin(c, 0xF0);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xC0); em16(c, 60);
    {
        uint16_t b_full = br_begin(c, 0xB0);
        em8(c, 0xE2); em8(c, 0x20);
        em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
        em8(c, 0xC2); em8(c, 0x20);
        em8(c, 0xE6); em8(c, DP_FBUF_LEN);
        br_end(c, b_full);
    }
    { op_jsr(c, c->rt->rt_unit_getc); };
    em8(c, 0x29); em16(c, 0x00FF);
    br_back(c, 0x80, p2);
    br_end(c, p1); br_end(c, p3); br_end(c, p4); br_end(c, b_cm); }
    op_jmp(c, p_parse);

    /* ---- rt_read_f32_w: formatted Fw.d from rt_line_getc into A32 ---- */
    c->rt->rt_read_f32_w = pc_now(c);
    op_stz_dp(c, DP_FBUF_LEN);
    op_lda_imm(c, 1); op_sta_dp(c, DP_FMODE);
    p_loop = pc_now(c);
    op_lda_dp(c, DP_FWID);
    p1 = br_begin(c, 0xF0);
    em8(c, 0xC6); em8(c, DP_FWID);
    op_jsr(c, c->rt->rt_line_getc);
    em8(c, 0xA4); em8(c, DP_FBUF_LEN);
    em8(c, 0xC0); em16(c, 60);
    p2 = br_begin(c, 0xB0);
    em8(c, 0xE2); em8(c, 0x20);
    em8(c, 0x99); em16(c, c->rt->str_tmp_addr);
    em8(c, 0xC2); em8(c, 0x20);
    em8(c, 0xE6); em8(c, DP_FBUF_LEN);
    br_end(c, p2);
    br_back(c, 0x80, p_loop);
    br_end(c, p1);
    op_jmp(c, p_parse);
}


/* =========================================================================
 * 6b. IEEE-754 Transcendentals: SIN, COS, TAN, EXP, LOG, LOG10, ATAN, ATAN2
 *     All intermediate state across JSR rt_* calls lives on the 65C816
 *     hardware stack (zero reliance on scratch DP surviving rt_f* calls).
 *     All IEEE-754 constants are exact 32-bit hex bit patterns for 100%
 *     bit-identical host/native codegen.
 * ========================================================================= */
#ifndef FORT_ON_FUZIX
static void op_pha16(Num32Ctx *c) { em8(c, 0x48); }
static void op_pla16(Num32Ctx *c) { em8(c, 0x68); }

static void load_a32_bits(Num32Ctx *c, uint32_t bits) {
    op_lda_imm(c, (uint16_t)(bits & 0xFFFFu));
    op_sta_dp(c, DP_A32_LO);
    op_lda_imm(c, (uint16_t)((bits >> 16) & 0xFFFFu));
    op_sta_dp(c, DP_A32_HI);
}

static void load_b32_bits(Num32Ctx *c, uint32_t bits) {
    op_lda_imm(c, (uint16_t)(bits & 0xFFFFu));
    op_sta_dp(c, DP_B32_LO);
    op_lda_imm(c, (uint16_t)((bits >> 16) & 0xFFFFu));
    op_sta_dp(c, DP_B32_HI);
}

/* Push 32-bit A32 onto stack (LO pushed first, HI on top: 1,S = HI, 3,S = LO) */
static void push_a32(Num32Ctx *c) {
    op_lda_dp(c, DP_A32_LO); op_pha16(c);
    op_lda_dp(c, DP_A32_HI); op_pha16(c);
}

static void pop_a32(Num32Ctx *c) {
    op_pla16(c); op_sta_dp(c, DP_A32_HI);
    op_pla16(c); op_sta_dp(c, DP_A32_LO);
}

static void pop_b32(Num32Ctx *c) {
    op_pla16(c); op_sta_dp(c, DP_B32_HI);
    op_pla16(c); op_sta_dp(c, DP_B32_LO);
}

/* Peek 32-bit float at stack byte offset `off` (1 = top HI, 3 = top LO) into A32 */
static void peek_a32(Num32Ctx *c, uint8_t off_hi) {
    em8(c, 0xA3); em8(c, off_hi);               /* LDA off_hi,S */
    op_sta_dp(c, DP_A32_HI);
    em8(c, 0xA3); em8(c, (uint8_t)(off_hi + 2u)); /* LDA off_lo,S */
    op_sta_dp(c, DP_A32_LO);
}

static void peek_b32(Num32Ctx *c, uint8_t off_hi) {
    em8(c, 0xA3); em8(c, off_hi);               /* LDA off_hi,S */
    op_sta_dp(c, DP_B32_HI);
    em8(c, 0xA3); em8(c, (uint8_t)(off_hi + 2u)); /* LDA off_lo,S */
    op_sta_dp(c, DP_B32_LO);
}

/* Evaluate c[0] + u*(c[1] + ... + u*c[n]) with u in A32 -> result in A32.
 * Preserves any caller stack data cleanly; uses only stack across rt_fmul/rt_fadd. */
static void emit_poly_eval(Num32Ctx *c, const uint32_t *coeffs, int deg) {
    int k;
    push_a32(c); /* [1,S..4,S] = u */
    load_a32_bits(c, coeffs[deg]);
    for (k = deg - 1; k >= 0; k--) {
        peek_b32(c, 1); /* B32 = u */
        op_jsr(c, c->rt->rt_fmul);
        load_b32_bits(c, coeffs[k]);
        op_jsr(c, c->rt->rt_fadd);
    }
    /* Drop u (4 bytes) from stack without clobbering DP_A32 */
    op_pla16(c);
    op_pla16(c);
}

static void emit_f32_transcendentals(Num32Ctx *c) {
    uint16_t rt_round_i32, rt_trig_reduce, rt_sin_poly, rt_cos_poly;
    uint16_t p1, p2, p3, j1, j2, j3, j_done;

    /* Minimax polynomials on [-pi/4, pi/4] in u = r^2:
     * sin(r) = r * (1 + u*(-1/6 + u*(1/120 - u/5040)))
     * cos(r) = 1 + u*(-1/2 + u*(1/24 + u*(-1/720 + u/40320))) */
    static const uint32_t sin_c[4] = {
        0x3F800000UL, /*  1.00000000e+00 */
        0xBE2AAAABUL, /* -1.66666672e-01 */
        0x3C088889UL, /*  8.33333377e-03 */
        0xB9500D01UL  /* -1.98412702e-04 */
    };
    static const uint32_t cos_c[5] = {
        0x3F800000UL, /*  1.00000000e+00 */
        0xBF000000UL, /* -5.00000000e-01 */
        0x3D2AAAABUL, /*  4.16666679e-02 */
        0xBAB60B61UL, /* -1.38888892e-03 */
        0x37D00D01UL  /*  2.48015876e-05 */
    };
    /* exp(r) on [-ln(2)/2, ln(2)/2]: 1 + r + r^2/2 + r^3/6 + r^4/24 + r^5/120 + r^6/720 */
    static const uint32_t exp_c[7] = {
        0x3F800000UL, /* 1.0 */
        0x3F800000UL, /* 1.0 */
        0x3F000000UL, /* 0.5 */
        0x3E2AAAABUL, /* 1/6 */
        0x3D2AAAABUL, /* 1/24 */
        0x3C088889UL, /* 1/120 */
        0x3AB60B61UL  /* 1/720 */
    };
    /* ln((1+s)/(1-s)) = s * (2 + s^2*(2/3 + s^2*(2/5 + s^2*(2/7)))) for |s| <= 0.1716 */
    static const uint32_t log_c[4] = {
        0x40000000UL, /* 2.0 */
        0x3F2AAAABUL, /* 0.66666669 */
        0x3ECCCCCDUL, /* 0.40000001 */
        0x3E924925UL  /* 0.28571430 */
    };
    /* atan(t) = t * (1 + u*(-1/3 + u*(1/5 - u/7))) for |t| <= tan(pi/12) = 0.26795 */
    static const uint32_t atan_c[4] = {
        0x3F800000UL, /*  1.0 */
        0xBEAAAAABUL, /* -0.33333334 */
        0x3E4CCCCDUL, /*  0.20000000 */
        0xBE124925UL  /* -0.14285715 */
    };

    uint16_t mask = c->rt->used_mask;
    rt_round_i32 = 0; rt_trig_reduce = 0; rt_sin_poly = 0; rt_cos_poly = 0;
    (void)rt_round_i32; (void)rt_trig_reduce; (void)rt_sin_poly; (void)rt_cos_poly;

    if (((mask & N32_F32_TRIG) && (c->rt->rt_fsin == 0 || c->rt->rt_fcos == 0)) ||
        ((mask & N32_F32_EXP)  && c->rt->rt_fexp == 0)) {
    /* ---- Helper: rt_round_i32: round float A32 to nearest signed int32 in A32 ---- */
    rt_round_i32 = pc_now(c);
    load_b32_bits(c, 0x3F000000UL); /* +0.5f */
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x8000u);
    em8(c, 0x05); em8(c, DP_B32_HI);
    op_sta_dp(c, DP_B32_HI);        /* copysign(0.5f, A32) */
    op_jsr(c, c->rt->rt_fadd);
    op_jmp(c, c->rt->rt_f32_to_i32);

    }

    if (mask & N32_F32_TRIG) {
    if (c->rt->rt_fsin == 0 || c->rt->rt_fcos == 0) {
    /* ---- Helper: rt_sin_poly: A32 = r in [-pi/4, pi/4] -> sin(r) in A32 ---- */
    rt_sin_poly = pc_now(c);
    push_a32(c); /* save r */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fmul); /* u = r^2 */
    emit_poly_eval(c, sin_c, 3);
    pop_b32(c); /* r */
    op_jmp(c, c->rt->rt_fmul);

    /* ---- Helper: rt_cos_poly: A32 = r in [-pi/4, pi/4] -> cos(r) in A32 ---- */
    rt_cos_poly = pc_now(c);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fmul); /* u = r^2 */
    emit_poly_eval(c, cos_c, 4);
    op_rts(c);

    /* ---- Helper: rt_trig_reduce:
     * Input:  A32 = angle x, hardware stack unaffected (called via JSR).
     *         Caller passes quadrant offset (0 for SIN, 1 for COS) in DP_T0!
     * Output: A32 = sin(x) or cos(x) according to initial quadrant offset. ---- */
    rt_trig_reduce = pc_now(c);
    op_lda_dp(c, DP_T0); op_pha16(c); /* [5,S] = q_off (0 or 1) */
    push_a32(c);                      /* [1,S..4,S] = x */
    load_b32_bits(c, 0x3F22F983UL);   /* 2/pi = 0.636619747f */
    op_jsr(c, c->rt->rt_fmul);
    op_jsr(c, rt_round_i32);          /* A32 = int32 k */

    /* Update q = (k_lo + q_off) & 3 at [5,S] */
    em8(c, 0xA3); em8(c, 5);          /* LDA 5,S (q_off) */
    em8(c, 0x18);
    em8(c, 0x65); em8(c, DP_A32_LO);
    em8(c, 0x29); em16(c, 0x0003u);
    em8(c, 0x83); em8(c, 5);          /* STA 5,S (quadrant 0..3) */

    /* kf = float(k) */
    op_jsr(c, c->rt->rt_i32_to_f32);
    /* Swap top-of-stack x with kf, keeping both: push kf => [1,S]=kf, [5,S]=x, [9,S]=q */
    push_a32(c);

    /* r = (x - kf * PI_HALF_HI) - kf * PI_HALF_LO
     * Exact split: PI_HALF_HI = 1.570796251296997f (0x3FC90FDA, low 12 mantissa bits = 0!)
     *              PI_HALF_LO = 7.54978995489e-08f (0x33A22168) */
    load_b32_bits(c, 0x3FC90FDAUL);
    op_jsr(c, c->rt->rt_fmul);        /* A32 = kf * PI_HALF_HI */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    peek_a32(c, 5);                   /* A32 = x */
    op_jsr(c, c->rt->rt_fsub);        /* A32 = x - kf * PI_HALF_HI */

    /* Replace x slot [5,S..8,S] with partial remainder */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x83); em8(c, 5);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x83); em8(c, 7);

    pop_a32(c);                       /* A32 = kf; stack now [1,S]=rem1, [5,S]=q */
    load_b32_bits(c, 0x33A22168UL);   /* PI_HALF_LO */
    op_jsr(c, c->rt->rt_fmul);        /* A32 = kf * PI_HALF_LO */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    pop_a32(c);                       /* A32 = rem1; stack now [1,S]=q */
    op_jsr(c, c->rt->rt_fsub);        /* A32 = r in [-pi/4, pi/4] */

    /* Evaluate poly based on bit 0 of q: 0 -> sin_poly(r), 1 -> cos_poly(r) */
    em8(c, 0xA3); em8(c, 1);          /* LDA 1,S (q) */
    em8(c, 0x29); em16(c, 0x0001u);
    p1 = br_begin(c, 0xD0);           /* BNE odd_q */
    op_jsr(c, rt_sin_poly);
    p2 = br_begin(c, 0x80);           /* BRA sign_q */
    br_end(c, p1);
    op_jsr(c, rt_cos_poly);
    br_end(c, p2);

    /* If bit 1 of q is set (q == 2 or 3), negate non-zero result */
    op_pla16(c);                      /* PLA -> q */
    em8(c, 0x29); em16(c, 0x0002u);
    p1 = br_begin(c, 0xF0);           /* BEQ done */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFFu);
    em8(c, 0x05); em8(c, DP_A32_LO);
    p2 = br_begin(c, 0xF0);           /* BEQ done (avoid -0.0) */
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x49); em16(c, 0x8000u);
    op_sta_dp(c, DP_A32_HI);
    br_end(c, p2);
    br_end(c, p1);
    op_rts(c);

    if (c->rt->rt_fsin == 0) {
    /* ---- rt_fsin: SIN(A32) -> A32 ---- */
    c->rt->rt_fsin = pc_now(c);
    op_stz_dp(c, DP_T0);
    op_jmp(c, rt_trig_reduce);

    }
    if (c->rt->rt_fcos == 0) {
    /* ---- rt_fcos: COS(A32) -> A32 ---- */
    c->rt->rt_fcos = pc_now(c);
    op_lda_imm(c, 1u);
    op_sta_dp(c, DP_T0);
    op_jmp(c, rt_trig_reduce);

    }
    }
    if (c->rt->rt_ftan == 0) {
    /* ---- rt_ftan: TAN(A32) -> A32 = SIN(x) / COS(x) ---- */
    c->rt->rt_ftan = pc_now(c);
    push_a32(c);                      /* [1,S] = x */
    op_jsr(c, c->rt->rt_fsin);        /* A32 = sin(x) */
    push_a32(c);                      /* [1,S] = sin(x), [5,S] = x */
    peek_a32(c, 5);                   /* A32 = x */
    op_jsr(c, c->rt->rt_fcos);        /* A32 = cos(x) */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    pop_a32(c);                       /* A32 = sin(x) */
    op_pla16(c); op_pla16(c);         /* drop x */
    op_jmp(c, c->rt->rt_fdiv);
    }

    }

    if ((mask & N32_F32_EXP) && c->rt->rt_fexp == 0) {
    /* ---- rt_fexp: EXP(A32) -> A32 ---- */
    c->rt->rt_fexp = pc_now(c);
    /* Clamp extreme inputs early so k = round(x * log2(e)) never overflows int16:
     * if x < -88.0f -> return 0.0f; if x > 88.7f -> return +MAX_FLOAT (0x7F7FFFFF) */
    push_a32(c);                      /* [1,S] = x */
    load_b32_bits(c, 0xC2B00000UL);   /* -88.0f */
    op_jsr(c, c->rt->rt_fcmp);        /* A = -1, 0, +1 */
    em8(c, 0xC9); em16(c, 0xFFFFu);   /* CMP #-1 */
    p1 = br_begin(c, 0xD0);           /* BNE check_hi */
    op_pla16(c); op_pla16(c);
    op_stz_dp(c, DP_A32_LO);
    op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    peek_a32(c, 1);
    load_b32_bits(c, 0x42B17000UL);   /* +88.71875f */
    op_jsr(c, c->rt->rt_fcmp);
    em8(c, 0xC9); em16(c, 0x0001u);   /* CMP #+1 */
    p1 = br_begin(c, 0xD0);           /* BNE in_range */
    op_pla16(c); op_pla16(c);
    load_a32_bits(c, 0x7F7FFFFFUL);
    op_rts(c);
    br_end(c, p1);

    /* k = round_nearest(x * log2(e)), where log2(e) = 1.44269502f (0x3FB8AA3B) */
    peek_a32(c, 1);                   /* A32 = x; [1,S] = x */
    load_b32_bits(c, 0x3FB8AA3BUL);
    op_jsr(c, c->rt->rt_fmul);
    op_jsr(c, rt_round_i32);          /* A32 = signed int32 k (-127..+128) */

    /* Push 16-bit k_lo below our work: currently [1,S..4,S] = x.
     * Pop x into B32, push k_lo, push x back => [1,S]=x, [5,S]=k_lo */
    pop_b32(c);                       /* B32 = x */
    op_lda_dp(c, DP_A32_LO); op_pha16(c); /* [1,S] = k_lo */
    op_lda_dp(c, DP_B32_LO); op_pha16(c);
    op_lda_dp(c, DP_B32_HI); op_pha16(c); /* [1,S..4,S] = x, [5,S] = k_lo */

    op_jsr(c, c->rt->rt_i32_to_f32);  /* A32 = kf */
    push_a32(c);                      /* [1,S]=kf, [5,S]=x, [9,S]=k_lo */

    /* Cody-Waite split: LN2_HI = 0.693145751953125f (0x3F317200), LN2_LO = 1.4286067653e-06f (0x35BFBE8E) */
    load_b32_bits(c, 0x3F317200UL);
    op_jsr(c, c->rt->rt_fmul);        /* kf * LN2_HI */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    peek_a32(c, 5);                   /* x */
    op_jsr(c, c->rt->rt_fsub);        /* x - kf * LN2_HI */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x83); em8(c, 5);
    op_lda_dp(c, DP_A32_LO); em8(c, 0x83); em8(c, 7);

    pop_a32(c);                       /* kf */
    load_b32_bits(c, 0x35BFBE8EUL);
    op_jsr(c, c->rt->rt_fmul);        /* kf * LN2_LO */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    pop_a32(c);                       /* rem1; stack now [1,S] = k_lo */
    op_jsr(c, c->rt->rt_fsub);        /* r in [-ln(2)/2, ln(2)/2] */

    emit_poly_eval(c, exp_c, 6);      /* A32 = exp(r) in [0.707, 1.414] */

    /* Scale IEEE-754 exponent by signed k_lo */
    op_pla16(c);                      /* A = signed k_lo */
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x7F80u);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); /* exp 0..255 */
    em8(c, 0x18);
    em8(c, 0x65); em8(c, DP_T0);      /* new_exp = exp + k */
    p1 = br_begin(c, 0x30);           /* BMI underflow (<= -1) */
    p2 = br_begin(c, 0xF0);           /* BEQ underflow (== 0, subnormal -> 0) */
    em8(c, 0xC9); em16(c, 255u);
    p3 = br_begin(c, 0x90);           /* BCC exp_ok */
    load_a32_bits(c, 0x7F7FFFFFUL);
    op_rts(c);
    br_end(c, p3);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A);
    em8(c, 0x0A); em8(c, 0x0A); em8(c, 0x0A); /* << 7 */
    op_sta_dp(c, DP_T0);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x807Fu);
    em8(c, 0x05); em8(c, DP_T0);
    op_sta_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);
    br_end(c, p2);
    op_stz_dp(c, DP_A32_LO);
    op_stz_dp(c, DP_A32_HI);
    op_rts(c);

    }

    if (mask & N32_F32_LOG) {
    if (c->rt->rt_flog == 0) {
    /* ---- rt_flog: LOG(A32) / ALOG(A32) -> A32 ---- */
    c->rt->rt_flog = pc_now(c);
    op_lda_dp(c, DP_A32_HI);
    j1 = lbr_begin(c, 0x30);          /* BMI non_pos */
    em8(c, 0x05); em8(c, DP_A32_LO);
    j2 = lbr_begin(c, 0xF0);          /* BEQ non_pos */

    /* Unbiased exponent e = ((A32_HI >> 7) & 0xFF) - 127; normalize m in [1.0, 2.0) */
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x7F80u);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x4A); em8(c, 0x4A); em8(c, 0x4A);
    em8(c, 0x38);
    em8(c, 0xE9); em16(c, 127u);
    op_sta_dp(c, DP_T0);              /* e */

    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x007Fu);
    em8(c, 0x09); em16(c, 0x3F80u);   /* m in [1.0, 2.0) */
    op_sta_dp(c, DP_A32_HI);

    /* Fold m into [sqrt(2)/2, sqrt(2)]: if m >= sqrt(2) (0x3FB504F3), m *= 0.5 and e++ */
    em8(c, 0xC9); em16(c, 0x3FB5u);
    p1 = br_begin(c, 0x90);           /* BCC keep_m (A32_HI < 0x3FB5) */
    p2 = br_begin(c, 0xD0);           /* BNE fold_m (A32_HI > 0x3FB5) */
    op_lda_dp(c, DP_A32_LO);
    em8(c, 0xC9); em16(c, 0x04F3u);
    p3 = br_begin(c, 0x90);           /* BCC keep_m */
    br_end(c, p2);
    /* fold_m: m *= 0.5 (subtract 0x0080 from exponent), e++ */
    em8(c, 0x38);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0xE9); em16(c, 0x0080u);
    op_sta_dp(c, DP_A32_HI);
    em8(c, 0xE6); em8(c, DP_T0);      /* INC DP_T0 (e++) */
    br_end(c, p1);
    br_end(c, p3);

    /* Push 16-bit signed e onto stack: [1,S] = e */
    op_lda_dp(c, DP_T0); op_pha16(c);

    /* Compute s = (m - 1.0f) / (m + 1.0f) */
    push_a32(c);                      /* [1,S] = m, [5,S] = e */
    load_b32_bits(c, 0x3F800000UL);   /* 1.0f */
    op_jsr(c, c->rt->rt_fsub);        /* m - 1 */
    push_a32(c);                      /* [1,S] = m-1, [5,S] = m, [9,S] = e */
    peek_a32(c, 5);                   /* m */
    load_b32_bits(c, 0x3F800000UL);
    op_jsr(c, c->rt->rt_fadd);        /* m + 1 */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    pop_a32(c);                       /* m - 1 */
    op_pla16(c); op_pla16(c);         /* drop m; stack now [1,S] = e */
    op_jsr(c, c->rt->rt_fdiv);        /* A32 = s */

    /* ln(m) = s * P(s^2) */
    push_a32(c);                      /* [1,S] = s, [5,S] = e */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fmul);        /* u = s^2 */
    emit_poly_eval(c, log_c, 3);
    pop_b32(c);                       /* s */
    op_jsr(c, c->rt->rt_fmul);        /* A32 = ln(m); stack now [1,S] = e */

    /* Swap ln(m) and e: pop e into T0, push ln(m), convert signed int16 e -> float */
    op_pla16(c); op_sta_dp(c, DP_T0); /* T0 = signed int16 e */
    push_a32(c);                      /* [1,S] = ln(m) */
    op_lda_dp(c, DP_T0); op_sta_dp(c, DP_A32_LO);
    op_stz_dp(c, DP_A32_HI);
    op_lda_dp(c, DP_A32_LO);
    p1 = br_begin(c, 0x10);           /* BPL pos_e */
    op_lda_imm(c, 0xFFFFu); op_sta_dp(c, DP_A32_HI);
    br_end(c, p1);
    op_jsr(c, c->rt->rt_i32_to_f32);  /* A32 = float(e) */
    load_b32_bits(c, 0x3F317218UL);   /* ln(2) = 0.69314718f */
    op_jsr(c, c->rt->rt_fmul);        /* e * ln(2) */
    pop_b32(c);                       /* ln(m) */
    op_jmp(c, c->rt->rt_fadd);

    jmp_end(c, j1);
    jmp_end(c, j2);
    op_stz_dp(c, DP_A32_LO);
    op_stz_dp(c, DP_A32_HI);
    op_rts(c);

    }
    /* ---- rt_flog10: LOG10(A32) / ALOG10(A32) -> A32 ---- */
    c->rt->rt_flog10 = pc_now(c);
    op_jsr(c, c->rt->rt_flog);
    load_b32_bits(c, 0x3EDE5BD9UL);   /* log10(e) = 0.434294482f */
    op_jmp(c, c->rt->rt_fmul);

    }

    if (mask & N32_F32_ATAN) {
    if (c->rt->rt_fatan == 0) {
    /* ---- rt_fatan: ATAN(A32) -> A32 ----
     * Flags word on stack: bit 15 = input negative, bit 0 = recip (|x| > 1), bit 1 = seg (z > tan(pi/12)) */
    c->rt->rt_fatan = pc_now(c);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x8000u);
    op_pha16(c);                      /* [1,S] = flags (bit 15 = sign) */
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x29); em16(c, 0x7FFFu);
    op_sta_dp(c, DP_A32_HI);          /* z = |x| */

    /* Stage 1: if z > 1.0f, z = 1.0f / z and flags |= 1 */
    push_a32(c);                      /* [1,S] = z, [5,S] = flags */
    load_b32_bits(c, 0x3F800000UL);
    op_jsr(c, c->rt->rt_fcmp);        /* A = +1 if z > 1.0 */
    em8(c, 0xC9); em16(c, 0x0001u);
    p1 = br_begin(c, 0xD0);           /* BNE no_recip */
    em8(c, 0xA3); em8(c, 5);
    em8(c, 0x09); em16(c, 0x0001u);
    em8(c, 0x83); em8(c, 5);          /* flags |= 1 */
    pop_b32(c);                       /* B32 = z */
    load_a32_bits(c, 0x3F800000UL);
    op_jsr(c, c->rt->rt_fdiv);        /* A32 = 1 / z */
    p2 = br_begin(c, 0x80);           /* BRA stage2 */
    br_end(c, p1);
    pop_a32(c);                       /* restore z */
    br_end(c, p2);

    /* Stage 2: if z > tan(pi/12) (0x3E8930A3 = 0.26794919f),
     * z = (z * sqrt(3) - 1.0f) / (z + sqrt(3)) and flags |= 2 */
    push_a32(c);                      /* [1,S] = z, [5,S] = flags */
    load_b32_bits(c, 0x3E8930A3UL);   /* tan(pi/12) */
    op_jsr(c, c->rt->rt_fcmp);
    em8(c, 0xC9); em16(c, 0x0001u);
    j1 = lbr_begin(c, 0xD0);          /* BNE no_seg */
    em8(c, 0xA3); em8(c, 5);
    em8(c, 0x09); em16(c, 0x0002u);
    em8(c, 0x83); em8(c, 5);          /* flags |= 2 */
    peek_a32(c, 1);                   /* z */
    load_b32_bits(c, 0x3FDDB3D7UL);   /* sqrt(3) = 1.73205078f */
    op_jsr(c, c->rt->rt_fmul);        /* z * sqrt(3) */
    load_b32_bits(c, 0x3F800000UL);
    op_jsr(c, c->rt->rt_fsub);        /* num = z*sqrt(3) - 1 */
    push_a32(c);                      /* [1,S] = num, [5,S] = z, [9,S] = flags */
    peek_a32(c, 5);                   /* z */
    load_b32_bits(c, 0x3FDDB3D7UL);   /* sqrt(3) */
    op_jsr(c, c->rt->rt_fadd);        /* den = z + sqrt(3) */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    pop_a32(c);                       /* num */
    op_pla16(c); op_pla16(c);         /* drop z; [1,S] = flags */
    op_jsr(c, c->rt->rt_fdiv);        /* t = num / den */
    j2 = jmp_begin(c);                /* JMP poly */
    jmp_end(c, j1);
    pop_a32(c);                       /* t = z; [1,S] = flags */
    jmp_end(c, j2);

    /* Evaluate atan(t) = t * P(t^2) on |t| <= 0.26795 */
    push_a32(c);                      /* [1,S] = t, [5,S] = flags */
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    op_jsr(c, c->rt->rt_fmul);        /* t^2 */
    emit_poly_eval(c, atan_c, 3);
    pop_b32(c);                       /* t */
    op_jsr(c, c->rt->rt_fmul);        /* A32 = atan(t); [1,S] = flags */

    /* If flags & 2: A32 += pi/6 (0x3F060A92 = 0.52359879f) */
    em8(c, 0xA3); em8(c, 1);
    em8(c, 0x29); em16(c, 0x0002u);
    p1 = br_begin(c, 0xF0);
    load_b32_bits(c, 0x3F060A92UL);
    op_jsr(c, c->rt->rt_fadd);
    br_end(c, p1);

    /* If flags & 1: A32 = pi/2 (0x3FC90FDB) - A32 */
    em8(c, 0xA3); em8(c, 1);
    em8(c, 0x29); em16(c, 0x0001u);
    p1 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_LO); op_sta_dp(c, DP_B32_LO);
    op_lda_dp(c, DP_A32_HI); op_sta_dp(c, DP_B32_HI);
    load_a32_bits(c, 0x3FC90FDBUL);
    op_jsr(c, c->rt->rt_fsub);
    br_end(c, p1);

    /* Apply original sign (flags & 0x8000) if A32 != 0 */
    op_pla16(c);                      /* flags */
    em8(c, 0x29); em16(c, 0x8000u);
    p1 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFFu);
    em8(c, 0x05); em8(c, DP_A32_LO);
    p2 = br_begin(c, 0xF0);
    op_lda_dp(c, DP_A32_HI);
    em8(c, 0x09); em16(c, 0x8000u);
    op_sta_dp(c, DP_A32_HI);
    br_end(c, p2);
    br_end(c, p1);
    op_rts(c);

    }
    /* ---- rt_fatan2: ATAN2(Y=A32, X=B32) -> A32 ---- */
    c->rt->rt_fatan2 = pc_now(c);
    /* Check if X == 0.0 */
    op_lda_dp(c, DP_B32_HI); em8(c, 0x29); em16(c, 0x7FFFu);
    em8(c, 0x05); em8(c, DP_B32_LO);
    p1 = br_begin(c, 0xD0);           /* BNE x_nonzero */
    /* X == 0: if Y == 0 -> 0.0; else copysign(pi/2, Y) */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x7FFFu);
    em8(c, 0x05); em8(c, DP_A32_LO);
    p2 = br_begin(c, 0xD0);
    op_stz_dp(c, DP_A32_LO); op_stz_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p2);
    op_lda_dp(c, DP_A32_HI); em8(c, 0x29); em16(c, 0x8000u);
    op_sta_dp(c, DP_T0);
    load_a32_bits(c, 0x3FC90FDBUL);   /* pi/2 */
    op_lda_dp(c, DP_A32_HI); em8(c, 0x05); em8(c, DP_T0);
    op_sta_dp(c, DP_A32_HI);
    op_rts(c);
    br_end(c, p1);

    /* X != 0: save X_HI and Y_HI signs on stack, compute atan(Y / X) */
    op_lda_dp(c, DP_A32_HI); op_pha16(c); /* [3,S] = Y_HI */
    op_lda_dp(c, DP_B32_HI); op_pha16(c); /* [1,S] = X_HI */
    op_jsr(c, c->rt->rt_fdiv);            /* A32 = Y / X */
    op_jsr(c, c->rt->rt_fatan);           /* A32 = atan(Y / X) */

    op_pla16(c);                          /* X_HI */
    j3 = lbr_begin(c, 0x10);              /* BPL x_pos (X > 0: done, pop Y_HI and RTS) */
    /* X < 0: if Y >= 0 (including +0.0) add pi, else subtract pi */
    op_pla16(c);                          /* Y_HI */
    p1 = br_begin(c, 0x30);               /* BMI y_neg */
    load_b32_bits(c, 0x40490FDBUL);       /* +pi */
    op_jmp(c, c->rt->rt_fadd);
    br_end(c, p1);
    load_b32_bits(c, 0x40490FDBUL);       /* +pi */
    op_jmp(c, c->rt->rt_fsub);

    jmp_end(c, j3);
    j_done = pc_now(c);
    (void)j_done;
    op_pla16(c);                          /* discard Y_HI */
    op_rts(c);
    }
}

#endif /* !FORT_ON_FUZIX */

void cg_num32_emit_runtime(CompilerState *cs, CgNum32RT *rt) {
    Num32Ctx ctx;
    uint16_t m = rt->used_mask;
    if (m == 0) return;

    ctx.cs = cs;
    ctx.rt = rt;

    if (rt->use_math_rom) {
        /* All 22 pure math/trig routines live in Bank $25 Math_ROM.raw */
        m &= (uint16_t)(N32_INT_IO | N32_F32_PRINT | N32_F32_READ);
        rt->used_mask = m;
        if (m & N32_INT_IO)    emit_int32_io(&ctx);
        if (m & N32_F32_PRINT) emit_f32_print(&ctx);
        if (m & N32_F32_READ)  emit_f32_read(&ctx);
        return;
    }

#ifndef FORT_ON_FUZIX
    /* Standalone / Math ROM build: expand transitive dependencies */
    if (m & (N32_F32_SQRT | N32_F32_TRIG | N32_F32_EXP | N32_F32_LOG |
             N32_F32_ATAN | N32_F32_PRINT | N32_F32_READ)) {
        m |= N32_F32_CORE;
    }
    if (m & (N32_F32_CORE | N32_INT_IO)) {
        m |= N32_INT_MATH;
    }
    rt->used_mask = m;

    if (m & N32_INT_MATH)  emit_int32_math(&ctx);
    if (m & N32_INT_IO)    emit_int32_io(&ctx);
    if (m & N32_F32_CORE) {
        emit_f32_conv_cmp(&ctx);
        emit_f32_addsub(&ctx);
        emit_f32_muldiv(&ctx);
    }
    if (m & N32_F32_SQRT)  emit_f32_sqrt_pow(&ctx);
    if (m & (N32_F32_TRIG | N32_F32_EXP | N32_F32_LOG | N32_F32_ATAN)) {
        emit_f32_transcendentals(&ctx);
    }
    if (m & N32_F32_PRINT) emit_f32_print(&ctx);
    if (m & N32_F32_READ)  emit_f32_read(&ctx);
#endif /* !FORT_ON_FUZIX */
}
