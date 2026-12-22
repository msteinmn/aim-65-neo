#ifndef CG_NUM32_H
#define CG_NUM32_H

#include "forneo.h"

/* Shared Flash Math ROM ($25:0000) fixed JSL jump-table vectors */
#define MATH_ROM_BASE        0x250000UL
#define MATH_ROM_DP_BASE     0x1000u
#define MATH_ROM_VEC_NEG32   0x250000UL
#define MATH_ROM_VEC_MUL32   0x250004UL
#define MATH_ROM_VEC_DIVMOD  0x250008UL
#define MATH_ROM_VEC_POW32   0x25000CUL
#define MATH_ROM_VEC_CMP32   0x250010UL
#define MATH_ROM_VEC_I2F     0x250014UL
#define MATH_ROM_VEC_F2I     0x250018UL
#define MATH_ROM_VEC_FADD    0x25001CUL
#define MATH_ROM_VEC_FSUB    0x250020UL
#define MATH_ROM_VEC_FMUL    0x250024UL
#define MATH_ROM_VEC_FDIV    0x250028UL
#define MATH_ROM_VEC_FCMP    0x25002CUL
#define MATH_ROM_VEC_FSQRT   0x250030UL
#define MATH_ROM_VEC_FPOW_I  0x250034UL
#define MATH_ROM_VEC_FSIN    0x250038UL
#define MATH_ROM_VEC_FCOS    0x25003CUL
#define MATH_ROM_VEC_FTAN    0x250040UL
#define MATH_ROM_VEC_FEXP    0x250044UL
#define MATH_ROM_VEC_FLOG    0x250048UL
#define MATH_ROM_VEC_FLOG10  0x25004CUL
#define MATH_ROM_VEC_FATAN   0x250050UL
#define MATH_ROM_VEC_FATAN2  0x250054UL

/* Direct Page scratch offsets for 32-bit INTEGER*4 & IEEE-754 REAL*4 ($00:1000 + off) */
#define DP_A32_LO   0x20
#define DP_A32_HI   0x22
#define DP_B32_LO   0x24
#define DP_B32_HI   0x26
#define DP_R32_LO   0x28
#define DP_R32_HI   0x2A
#define DP_C32_LO   0x2C
#define DP_C32_HI   0x2E
#define DP_D32_LO   0x30
#define DP_D32_HI   0x32

#define DP_FSGN     0x34
#define DP_FSGN_A   0x36
#define DP_FSGN_B   0x38
#define DP_FEXP_A   0x3A
#define DP_FEXP_B   0x3C
#define DP_FMAN_AL  0x3E
#define DP_FMAN_AH  0x40
#define DP_FMAN_BL  0x42
#define DP_FMAN_BH  0x44
#define DP_FCNT     0x46
#define DP_FP0      0x48
#define DP_FP1      0x4A
#define DP_FP2      0x4C
#define DP_FWID     0x50
#define DP_FDEC     0x52
#define DP_FBUF_LEN 0x54
#define DP_FEXP_DEC 0x56

/* Runtime usage bitmask for dead-code stripping of unused 32-bit/FP routines */
#define N32_INT_MATH   0x0001u
#define N32_INT_IO     0x0002u
#define N32_F32_CORE   0x0004u
#define N32_F32_SQRT   0x0008u
#define N32_F32_TRIG   0x0010u
#define N32_F32_EXP    0x0020u
#define N32_F32_LOG    0x0040u
#define N32_F32_ATAN   0x0080u
#define N32_F32_PRINT  0x0100u
#define N32_F32_READ   0x0200u

enum Num32RtId {
    N32_ID_NEG32_A = 0,
    N32_ID_MUL32,
    N32_ID_DIVMOD32,
    N32_ID_POW32,
    N32_ID_CMP32,
    N32_ID_PRINT_I32,
    N32_ID_PRINT_I32_W,
    N32_ID_READ_I32,
    N32_ID_READ_I32_W,
    N32_ID_I32_TO_F32,
    N32_ID_F32_TO_I32,
    N32_ID_FADD,
    N32_ID_FSUB,
    N32_ID_FMUL,
    N32_ID_FDIV,
    N32_ID_FCMP,
    N32_ID_FSQRT,
    N32_ID_FPOW_I,
    N32_ID_FSIN,
    N32_ID_FCOS,
    N32_ID_FTAN,
    N32_ID_FEXP,
    N32_ID_FLOG,
    N32_ID_FLOG10,
    N32_ID_FATAN,
    N32_ID_FATAN2,
    N32_ID_PRINT_F32_W,
    N32_ID_PRINT_E32_W,
    N32_ID_READ_F32,
    N32_ID_READ_F32_W
};

typedef struct {
    uint8_t  *code;
    uint16_t *pc;
    uint16_t  code_max;
    uint16_t  rt_unit_putc;
    uint16_t  rt_unit_getc;
    uint16_t  str_tmp_addr;
    uint16_t  rt_print_spaces;
    uint16_t  rt_line_getc;
    uint16_t  used_mask;
    uint8_t   use_math_rom;
#ifdef FORT_TARGET_FUZIX
    uint16_t rt_mrom_in;
    uint16_t rt_mrom_out;
#endif

    /* Emitted 32-bit runtime entry points (16-bit Bank $02 offsets) */
    uint16_t  rt_neg32_a;
    uint16_t  rt_mul32;
    uint16_t  rt_divmod32;
    uint16_t  rt_pow32;
    uint16_t  rt_cmp32;
    uint16_t  rt_print_i32;
    uint16_t  rt_print_i32_w;
    uint16_t  rt_read_i32;
    uint16_t  rt_read_i32_w;

    uint16_t  rt_i32_to_f32;
    uint16_t  rt_f32_to_i32;
    uint16_t  rt_fadd;
    uint16_t  rt_fsub;
    uint16_t  rt_fmul;
    uint16_t  rt_fdiv;
    uint16_t  rt_fcmp;
    uint16_t  rt_fsqrt;
    uint16_t  rt_fpow_i;
    uint16_t  rt_fsin;
    uint16_t  rt_fcos;
    uint16_t  rt_ftan;
    uint16_t  rt_fexp;
    uint16_t  rt_flog;
    uint16_t  rt_flog10;
    uint16_t  rt_fatan;
    uint16_t  rt_fatan2;
    uint16_t  rt_print_f32_w;
    uint16_t  rt_print_e32_w;
    uint16_t  rt_read_f32;
    uint16_t  rt_read_f32_w;
} CgNum32RT;

void cg_num32_emit_runtime(CompilerState *cs, CgNum32RT *rt);

#endif /* CG_NUM32_H */
