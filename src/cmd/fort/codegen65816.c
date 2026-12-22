#include "forneo.h"
#include "cg_num32.h"
#include <string.h>

/* =========================================================================
 * FOR-NEO v1 65C816 Native 16-bit Code Generator (Bank $02 Standalone .PGZ)
 *
 * CPU Mode: Native 65C816 (E=0, M=0, X=0), DBR=$02, DP=$00:1000, SP=$00:0FFF
 * Memory Map in Bank $02:
 *   $02:0000 .. $02:7FFF  Prologue + Runtime Stub + Compiled Code + Strings
 *   $02:8000 .. $02:FFFF  Static Unit Data (Dummy Ptr Tables + Locals + Arrays)
 * ========================================================================= */

#ifdef FORT_TARGET_FUZIX
#ifdef FORT_ON_FUZIX
#define CG_CODE_MAX         18432
#else
#define CG_CODE_MAX         24576
#endif
#define CG_IS_FUZIX(cs)     ((cs)->target_fuzix)
#define CG_EFF_LINE_BUF(cs) (CG_IS_FUZIX(cs) ? CG_FUZIX_LINE_BUF : CG_IO_LINE_BUF)
#define CG_EFF_STR_TMP(cs)  (CG_IS_FUZIX(cs) ? CG_FUZIX_STR_TMP  : CG_STR_TMP)
#else
#define CG_CODE_MAX         18432
#define CG_IS_FUZIX(cs)     (0)
#define CG_EFF_LINE_BUF(cs) (CG_IO_LINE_BUF)
#define CG_EFF_STR_TMP(cs)  (CG_STR_TMP)
#endif
#define CG_DATA_BASE        0x8000u
#define CG_DATA_LIMIT       0xFD00u
#define CG_IO_LINE_BUF      0xFD00u
#define CG_STR_TMP          0xFE00u
#define CG_FUZIX_CODE_BASE  0x1010u
#define CG_FUZIX_DATA_BASE  0x7000u
#define CG_FUZIX_DATA_LIM   0xE600u
#define CG_FUZIX_UNIT_TBL   0xE600u
#define CG_FUZIX_UNIT_SZ    64u
#define CG_FUZIX_UNIT_SLOTS 8u
#define CG_FUZIX_LINE_BUF   0xEA00u
#define CG_FUZIX_STR_TMP    0xEC00u
#define CG_FUZIX_PATH_BUF   0xED00u
#define CG_FUZIX_SEEK_OFF   0xEE00u
#define CG_FUZIX_IO_CH      0xEE04u
#define CG_FUZIX_CUR_FD     0xEE06u
#define FUZIX_SYS_EXIT      0u
#define FUZIX_SYS_OPEN      1u
#define FUZIX_SYS_CLOSE     2u
#define FUZIX_SYS_UNLINK    6u
#define FUZIX_SYS_READ      7u
#define FUZIX_SYS_WRITE     8u
#define FUZIX_SYS_LSEEK     9u
#define FUZIX_O_RDONLY      0x0000u
#define FUZIX_O_WRONLY      0x0001u
#define FUZIX_O_RDWR        0x0002u
#define FUZIX_O_CREAT       0x0100u
#define FUZIX_O_TRUNC       0x0400u

#define CG_MAX_DO_FRAMES      16
#define CG_MAX_CALL_FIXUPS    128
#ifdef FORT_ON_FUZIX
#define CG_MAX_COMMON_FIXUPS  256
#define CG_MAX_N32_FIXUPS     128
#else
#define CG_MAX_COMMON_FIXUPS  512
#define CG_MAX_N32_FIXUPS     512
#endif
#define CG_MAX_BASE_FIXUPS    128

#define RT_BASE_CHAR_OPS      0x0001u
#define RT_BASE_FMT_IO        0x0002u

enum BaseRtId {
    RT_ID_STR_COPY = 0,
    RT_ID_STR_CMP,
    RT_ID_PRINT_CHARS,
    RT_ID_PRINT_SPACES,
    RT_ID_READ_CHARS,
    RT_ID_READ_LINE,
    RT_ID_LINE_GETC,
    RT_ID_PRINT_I16_W,
    RT_ID_PRINT_CHARS_W,
    RT_ID_READ_I16_W,
    RT_ID_READ_CHARS_W,
    RT_ID_PRINT_BOOL_W,
    RT_ID_READ_BOOL_W,
    RT_ID_IF_CLEAR,
    RT_ID_OUT_BUF_BEGIN,
    RT_ID_OUT_BUF_FLUSH,
    RT_ID_OUT_BUF_END
};

/* Direct Page scratch offsets ($00:1000 + off) */
#define DP_T0      0x00
#define DP_T1      0x02
#define DP_T2      0x04
#define DP_T3      0x06
#define DP_PTR     0x08
#define DP_NEG      0x0A
#define DP_SPTR0    0x0C
#define DP_SLEN0    0x0E
#define DP_SPTR1    0x10
#define DP_SLEN1    0x12
#define DP_FCOL     0x14
#define DP_FLEN     0x16
#define DP_FMODE    0x18
#define DP_LAST_CR  0x1A
#define DP_IO_MODE  0xE0  /* 0 = console UART, 1..2 = SD slot, 3 = internal */
#define DP_IO_EOF   0xE2  /* Non-zero when VEC_SD_READ_BYTE/IF hits EOF     */
#define DP_IO_ERR   0xE4  /* Non-zero when SD-DOS I/O reports error (C=1)   */
#define DP_IF_PTR   0xE6  /* Internal file / record buffer base address     */
#define DP_IF_LEN   0xE8  /* Internal file / record buffer length           */
#define DP_IF_POS   0xEA  /* Internal file / record buffer cursor (0..len)  */
#define DP_OUT_MAX  0xEC  /* Max column written in current record buffer    */
#define DP_OUT_SAV  0xEE  /* Saved DP_IO_MODE during tab-buffered WRITE     */
#define DP_SAV_SP  0xF0
#define DP_SAV_DP  0xF2
#define DP_SAV_DBR 0xF4

/* ROM Monitor 24-bit JSL vectors (calypsi/drivers/monitor_api.s) */
#define VEC_UART_PUTC      0x00FF8Cu
#define VEC_UART_GETC      0x00FF90u
#define VEC_SD_OPEN_IN     0x00FFA0u
#define VEC_SD_OPEN_OUT    0x00FFA4u
#define VEC_SD_READ_BYTE   0x00FFA8u
#define VEC_SD_WRITE_BYTE  0x00FFACu
#define VEC_SD_CLOSE_IN    0x00FFB0u
#define VEC_SD_CLOSE_OUT   0x00FFB4u
#define VEC_SD_UNLINK      0x00FFB8u
#define VEC_SD_SEEK        0x00FFDCu

typedef struct {
    uint16_t patch_off;
    uint16_t glob_idx;
} CallFixup;

typedef struct {
    uint16_t patch_off;
    uint8_t  rt_id;
} Num32Fixup;

typedef struct {
    uint16_t patch_off;
    uint8_t  rt_id;
} BaseRtFixup;

typedef struct {
    uint16_t patch_off;
    uint8_t  common_idx;
    uint16_t byte_off;
} CommonFixup;

typedef struct {
    uint16_t false_patch;
    uint16_t end_patches[8];
    uint8_t  end_count;
} IfPatchFrame;

typedef struct {
    uint32_t target_label;
    int16_t  var_sym;
    uint16_t limit_addr;
    uint16_t step_addr;
    uint16_t loop_top;
    uint16_t exit_patch;
} DoPatchFrame;

typedef struct {
    uint8_t      code[CG_CODE_MAX];
    uint16_t     pc;
    uint16_t     data_ptr;

    /* Runtime entry points (16-bit offsets in Bank $02) */
    uint16_t     rt_exit;
    uint16_t rt_unit_putc;
    uint16_t rt_unit_getc;
    uint16_t unit_tbl_off;
    uint16_t rt_io_flush_to_in;
#ifdef FORT_TARGET_FUZIX
    uint16_t rt_mrom_in;
    uint16_t rt_mrom_out;
#endif
    uint16_t rt_io_seek_zero;
    uint16_t rt_io_seek_end;
    uint16_t rt_io_backspace;
    uint16_t     rt_mul16;
    uint16_t     rt_divmod16;
    uint16_t     rt_pow16;
    uint16_t     rt_print_str;
    uint16_t     rt_print_i16;
    uint16_t     rt_print_bool;
    uint16_t     rt_print_nl;
    uint16_t     rt_read_i16;
    uint16_t     rt_str_copy;
    uint16_t     rt_str_cmp;
    uint16_t     rt_print_chars;
    uint16_t     rt_print_spaces;
    uint16_t     rt_read_chars;
    uint16_t     rt_read_line;
    uint16_t     rt_line_getc;
    uint16_t     rt_print_i16_w;
    uint16_t     rt_print_chars_w;
    uint16_t     rt_read_i16_w;
    uint16_t     rt_read_chars_w;
    uint16_t     rt_print_bool_w;
    uint16_t     rt_read_bool_w;
    uint16_t     rt_if_clear;
    uint16_t     rt_out_buf_begin;
    uint16_t     rt_out_buf_flush;
    uint16_t     rt_out_buf_end;
    CgNum32RT    num32;

    /* Global patches */
    uint16_t     data_init_jsr_patch;
    uint16_t     main_jsr_patch;
    uint16_t     bss_len_patch;
    CallFixup    call_fixups[CG_MAX_CALL_FIXUPS];
    uint16_t     call_fixup_count;
    Num32Fixup   n32_fixups[CG_MAX_N32_FIXUPS];
    uint16_t     n32_fixup_count;
    BaseRtFixup  base_fixups[CG_MAX_BASE_FIXUPS];
    uint16_t     base_fixup_count;
    uint16_t     base_rt_mask;
    CommonFixup  common_fixups[CG_MAX_COMMON_FIXUPS];
    uint16_t     common_fixup_count;

    /* Per-unit structured control patches */
    IfPatchFrame if_stack[FN_MAX_CTRL_DEPTH];
    uint8_t      if_depth;
    DoPatchFrame do_stack[CG_MAX_DO_FRAMES];
    uint8_t      do_depth;
} CodeGen;

static CodeGen g_cg;

/* --- Low-level 65C816 emitters --- */
static void em8(CompilerState *cs, uint8_t b) {
    if (g_cg.pc >= CG_CODE_MAX) {
        fn_error(cs, DIAG_LIMIT, 0, "Generated 65C816 code exceeds %u bytes", CG_CODE_MAX);
        return;
    }
    g_cg.code[g_cg.pc++] = b;
}

static void em16(CompilerState *cs, uint16_t w) {
    em8(cs, (uint8_t)(w & 0xFFu));
    em8(cs, (uint8_t)((w >> 8) & 0xFFu));
}

static void em24(CompilerState *cs, uint32_t v) {
    em8(cs, (uint8_t)(v & 0xFFu));
    em8(cs, (uint8_t)((v >> 8) & 0xFFu));
    em8(cs, (uint8_t)((v >> 16) & 0xFFu));
}

static void patch16(uint16_t off, uint16_t val) {
    g_cg.code[off]     = (uint8_t)(val & 0xFFu);
    g_cg.code[off + 1] = (uint8_t)((val >> 8) & 0xFFu);
}

/* Safe forward/backward relative branch helpers (eliminates manual offset math) */
static uint16_t br_begin(CompilerState *cs, uint8_t opcode) {
    uint16_t patch;
    em8(cs, opcode);
    patch = g_cg.pc;
    em8(cs, 0);
    return patch;
}

static void br_end(uint16_t patch) {
    g_cg.code[patch] = (uint8_t)(g_cg.pc - (patch + 1u));
}

static void br_back(CompilerState *cs, uint8_t opcode, uint16_t target) {
    em8(cs, opcode);
    em8(cs, (uint8_t)(target - (g_cg.pc + 1u)));
}

static uint16_t alloc_data(CompilerState *cs, uint16_t bytes) {
    uint16_t addr = g_cg.data_ptr;
    uint16_t lim = CG_IS_FUZIX(cs) ? CG_FUZIX_DATA_LIM : CG_DATA_LIMIT;
    if ((uint32_t)addr + bytes > lim) {
        fn_error(cs, DIAG_LIMIT, 0, "Static Fortran data exceeds bank limit");
        return CG_IS_FUZIX(cs) ? CG_FUZIX_DATA_BASE : CG_DATA_BASE;
    }
    g_cg.data_ptr = (uint16_t)(addr + bytes);
    return addr;
}

/* Common 65C816 opcode helpers (16-bit M/X mode) */
static void op_lda_imm(CompilerState *cs, uint16_t v) { em8(cs, 0xA9); em16(cs, v); }

static void op_lda_abs(CompilerState *cs, uint16_t a) { em8(cs, 0xAD); em16(cs, a); }
static void op_lda_dp(CompilerState *cs, uint8_t d)   { em8(cs, 0xA5); em8(cs, d); }
static void op_lda_ind(CompilerState *cs, uint8_t d)  { em8(cs, 0xB2); em8(cs, d); }
static void op_sta_abs(CompilerState *cs, uint16_t a) { em8(cs, 0x8D); em16(cs, a); }
static void op_sta_dp(CompilerState *cs, uint8_t d)   { em8(cs, 0x85); em8(cs, d); }
static void op_sta_ind(CompilerState *cs, uint8_t d)  { em8(cs, 0x92); em8(cs, d); }
static void op_adc_dp(CompilerState *cs, uint8_t d)   { em8(cs, 0x65); em8(cs, d); }
static void op_sbc_dp(CompilerState *cs, uint8_t d)   { em8(cs, 0xE5); em8(cs, d); }
static void op_cmp_dp(CompilerState *cs, uint8_t d)   { em8(cs, 0xC5); em8(cs, d); }
static void op_jsr(CompilerState *cs, uint16_t a)     { em8(cs, 0x20); em16(cs, a); }

static uint16_t base_rt_need_bit(uint8_t rt_id) {
    switch (rt_id) {
        case RT_ID_STR_COPY: case RT_ID_STR_CMP: case RT_ID_PRINT_CHARS:
        case RT_ID_PRINT_SPACES: case RT_ID_READ_CHARS:
            return RT_BASE_CHAR_OPS;
        case RT_ID_READ_LINE: case RT_ID_LINE_GETC: case RT_ID_PRINT_I16_W:
        case RT_ID_PRINT_CHARS_W: case RT_ID_READ_I16_W: case RT_ID_READ_CHARS_W:
        case RT_ID_PRINT_BOOL_W: case RT_ID_READ_BOOL_W: case RT_ID_IF_CLEAR:
        case RT_ID_OUT_BUF_BEGIN: case RT_ID_OUT_BUF_FLUSH: case RT_ID_OUT_BUF_END:
            return RT_BASE_FMT_IO;
        default:
            return 0;
    }
}

static uint16_t base_rt_resolve_addr(uint8_t rt_id) {
    switch (rt_id) {
        case RT_ID_STR_COPY:      return g_cg.rt_str_copy;
        case RT_ID_STR_CMP:       return g_cg.rt_str_cmp;
        case RT_ID_PRINT_CHARS:   return g_cg.rt_print_chars;
        case RT_ID_PRINT_SPACES:  return g_cg.rt_print_spaces;
        case RT_ID_READ_CHARS:    return g_cg.rt_read_chars;
        case RT_ID_READ_LINE:     return g_cg.rt_read_line;
        case RT_ID_LINE_GETC:     return g_cg.rt_line_getc;
        case RT_ID_PRINT_I16_W:   return g_cg.rt_print_i16_w;
        case RT_ID_PRINT_CHARS_W: return g_cg.rt_print_chars_w;
        case RT_ID_READ_I16_W:    return g_cg.rt_read_i16_w;
        case RT_ID_READ_CHARS_W:  return g_cg.rt_read_chars_w;
        case RT_ID_PRINT_BOOL_W:  return g_cg.rt_print_bool_w;
        case RT_ID_READ_BOOL_W:   return g_cg.rt_read_bool_w;
        case RT_ID_IF_CLEAR:      return g_cg.rt_if_clear;
        case RT_ID_OUT_BUF_BEGIN: return g_cg.rt_out_buf_begin;
        case RT_ID_OUT_BUF_FLUSH: return g_cg.rt_out_buf_flush;
        case RT_ID_OUT_BUF_END:   return g_cg.rt_out_buf_end;
        default:                  return 0;
    }
}

static void op_call_base_abs(CompilerState *cs, uint8_t opcode, uint8_t rt_id) {
    g_cg.base_rt_mask |= base_rt_need_bit(rt_id);
    if (g_cg.base_fixup_count >= CG_MAX_BASE_FIXUPS) {
        fn_error(cs, DIAG_LIMIT, 0, "Too many base runtime calls (> %u)", CG_MAX_BASE_FIXUPS);
        return;
    }
    em8(cs, opcode);
    g_cg.base_fixups[g_cg.base_fixup_count].patch_off = g_cg.pc;
    g_cg.base_fixups[g_cg.base_fixup_count].rt_id     = rt_id;
    g_cg.base_fixup_count++;
    em16(cs, 0x0000);
}

static void op_jsr_base(CompilerState *cs, uint8_t rt_id) {
    op_call_base_abs(cs, 0x20, rt_id);
}

static void op_jmp_base(CompilerState *cs, uint8_t rt_id) {
    op_call_base_abs(cs, 0x4C, rt_id);
}

static uint16_t n32_need_bit(uint8_t rt_id) {
    switch (rt_id) {
        case N32_ID_NEG32_A: case N32_ID_MUL32: case N32_ID_DIVMOD32:
        case N32_ID_POW32:   case N32_ID_CMP32:
            return N32_INT_MATH;
        case N32_ID_PRINT_I32: case N32_ID_PRINT_I32_W:
        case N32_ID_READ_I32:  case N32_ID_READ_I32_W:
            return N32_INT_IO;
        case N32_ID_I32_TO_F32: case N32_ID_F32_TO_I32:
        case N32_ID_FADD: case N32_ID_FSUB: case N32_ID_FMUL:
        case N32_ID_FDIV: case N32_ID_FCMP:
            return N32_F32_CORE;
        case N32_ID_FSQRT: case N32_ID_FPOW_I:
            return N32_F32_SQRT;
        case N32_ID_FSIN: case N32_ID_FCOS: case N32_ID_FTAN:
            return N32_F32_TRIG;
        case N32_ID_FEXP:
            return N32_F32_EXP;
        case N32_ID_FLOG: case N32_ID_FLOG10:
            return N32_F32_LOG;
        case N32_ID_FATAN: case N32_ID_FATAN2:
            return N32_F32_ATAN;
        case N32_ID_PRINT_F32_W: case N32_ID_PRINT_E32_W:
            return N32_F32_PRINT;
        case N32_ID_READ_F32: case N32_ID_READ_F32_W:
            return N32_F32_READ;
        default:
            return 0;
    }
}

static uint16_t n32_resolve_addr(uint8_t rt_id) {
    switch (rt_id) {
        case N32_ID_NEG32_A:     return g_cg.num32.rt_neg32_a;
        case N32_ID_MUL32:       return g_cg.num32.rt_mul32;
        case N32_ID_DIVMOD32:    return g_cg.num32.rt_divmod32;
        case N32_ID_POW32:       return g_cg.num32.rt_pow32;
        case N32_ID_CMP32:       return g_cg.num32.rt_cmp32;
        case N32_ID_PRINT_I32:   return g_cg.num32.rt_print_i32;
        case N32_ID_PRINT_I32_W: return g_cg.num32.rt_print_i32_w;
        case N32_ID_READ_I32:    return g_cg.num32.rt_read_i32;
        case N32_ID_READ_I32_W:  return g_cg.num32.rt_read_i32_w;
        case N32_ID_I32_TO_F32:  return g_cg.num32.rt_i32_to_f32;
        case N32_ID_F32_TO_I32:  return g_cg.num32.rt_f32_to_i32;
        case N32_ID_FADD:        return g_cg.num32.rt_fadd;
        case N32_ID_FSUB:        return g_cg.num32.rt_fsub;
        case N32_ID_FMUL:        return g_cg.num32.rt_fmul;
        case N32_ID_FDIV:        return g_cg.num32.rt_fdiv;
        case N32_ID_FCMP:        return g_cg.num32.rt_fcmp;
        case N32_ID_FSQRT:       return g_cg.num32.rt_fsqrt;
        case N32_ID_FPOW_I:      return g_cg.num32.rt_fpow_i;
        case N32_ID_FSIN:        return g_cg.num32.rt_fsin;
        case N32_ID_FCOS:        return g_cg.num32.rt_fcos;
        case N32_ID_FTAN:        return g_cg.num32.rt_ftan;
        case N32_ID_FEXP:        return g_cg.num32.rt_fexp;
        case N32_ID_FLOG:        return g_cg.num32.rt_flog;
        case N32_ID_FLOG10:      return g_cg.num32.rt_flog10;
        case N32_ID_FATAN:       return g_cg.num32.rt_fatan;
        case N32_ID_FATAN2:      return g_cg.num32.rt_fatan2;
        case N32_ID_PRINT_F32_W: return g_cg.num32.rt_print_f32_w;
        case N32_ID_PRINT_E32_W: return g_cg.num32.rt_print_e32_w;
        case N32_ID_READ_F32:    return g_cg.num32.rt_read_f32;
        case N32_ID_READ_F32_W:  return g_cg.num32.rt_read_f32_w;
        default:                 return 0;
    }
}

static void op_jmp(CompilerState *cs, uint16_t a)     { em8(cs, 0x4C); em16(cs, a); }
static void op_jsl(CompilerState *cs, uint32_t a)     { em8(cs, 0x22); em24(cs, a); }

static uint32_t n32_math_rom_vec(uint8_t rt_id) {
    switch (rt_id) {
        case N32_ID_NEG32_A:    return MATH_ROM_VEC_NEG32;
        case N32_ID_MUL32:      return MATH_ROM_VEC_MUL32;
        case N32_ID_DIVMOD32:   return MATH_ROM_VEC_DIVMOD;
        case N32_ID_POW32:      return MATH_ROM_VEC_POW32;
        case N32_ID_CMP32:      return MATH_ROM_VEC_CMP32;
        case N32_ID_I32_TO_F32: return MATH_ROM_VEC_I2F;
        case N32_ID_F32_TO_I32: return MATH_ROM_VEC_F2I;
        case N32_ID_FADD:       return MATH_ROM_VEC_FADD;
        case N32_ID_FSUB:       return MATH_ROM_VEC_FSUB;
        case N32_ID_FMUL:       return MATH_ROM_VEC_FMUL;
        case N32_ID_FDIV:       return MATH_ROM_VEC_FDIV;
        case N32_ID_FCMP:       return MATH_ROM_VEC_FCMP;
        case N32_ID_FSQRT:      return MATH_ROM_VEC_FSQRT;
        case N32_ID_FPOW_I:     return MATH_ROM_VEC_FPOW_I;
        case N32_ID_FSIN:       return MATH_ROM_VEC_FSIN;
        case N32_ID_FCOS:       return MATH_ROM_VEC_FCOS;
        case N32_ID_FTAN:       return MATH_ROM_VEC_FTAN;
        case N32_ID_FEXP:       return MATH_ROM_VEC_FEXP;
        case N32_ID_FLOG:       return MATH_ROM_VEC_FLOG;
        case N32_ID_FLOG10:     return MATH_ROM_VEC_FLOG10;
        case N32_ID_FATAN:      return MATH_ROM_VEC_FATAN;
        case N32_ID_FATAN2:     return MATH_ROM_VEC_FATAN2;
        default:                return 0UL;
    }
}

static void op_jsr_n32(CompilerState *cs, uint8_t rt_id) {
    if (g_cg.num32.use_math_rom) {
        uint32_t rom_vec = n32_math_rom_vec(rt_id);
        if (rom_vec != 0UL) {
#ifdef FORT_TARGET_FUZIX
            if (g_cg.num32.rt_mrom_in != 0u) {
                op_jsr(cs, g_cg.num32.rt_mrom_in);
                op_jsl(cs, rom_vec);
                op_jsr(cs, g_cg.num32.rt_mrom_out);
                return;
            }
#endif
            op_jsl(cs, rom_vec);
            return;
        }
    }
    g_cg.num32.used_mask |= n32_need_bit(rt_id);
    if (g_cg.n32_fixup_count >= CG_MAX_N32_FIXUPS) {
        fn_error(cs, DIAG_LIMIT, 0, "Too many 32-bit runtime calls (> %u)", CG_MAX_N32_FIXUPS);
        return;
    }
    em8(cs, 0x20);
    g_cg.n32_fixups[g_cg.n32_fixup_count].patch_off = g_cg.pc;
    g_cg.n32_fixups[g_cg.n32_fixup_count].rt_id     = rt_id;
    g_cg.n32_fixup_count++;
    em16(cs, 0x0000);
}

/* Call an SD-DOS ROM jump vector while preserving X, Y, A (low byte), and Carry,
 * and restoring the Fortran runtime's DBR (=PBR=$02), DPR (=$0200), and REP #$30. */
static void op_jsl_sddos(CompilerState *cs, uint32_t vec) {
    em8(cs, 0xDA);                      /* PHX */
    em8(cs, 0x5A);                      /* PHY */
    op_jsl(cs, vec);
    em8(cs, 0x08);                      /* PHP (save Carry from SD-DOS) */
    em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
    em8(cs, 0x48);                      /* PHA (save read byte in A) */
    em8(cs, 0x4B);                      /* PHK */
    em8(cs, 0xAB);                      /* PLB (restore DBR = PBR) */
    op_lda_imm(cs, MATH_ROM_DP_BASE);
    em8(cs, 0x5B);                      /* TCD (restore DPR = $1000) */
    em8(cs, 0x68);                      /* PLA (restore A) */
    em8(cs, 0x28);                      /* PLP (restore Carry) */
    em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 (preserves Carry!) */
    em8(cs, 0x7A);                      /* PLY (preserves Carry!) */
    em8(cs, 0xFA);                      /* PLX (preserves Carry!) */
}
static void op_rts(CompilerState *cs)                 { em8(cs, 0x60); }
static void op_pha(CompilerState *cs)                 { em8(cs, 0x48); }
static void op_pla(CompilerState *cs)                 { em8(cs, 0x68); }
static void op_clc(CompilerState *cs)                 { em8(cs, 0x18); }
static void op_sec(CompilerState *cs)                 { em8(cs, 0x38); }

/* Emit JMP if A == 0, returning offset of 16-bit target to patch */
static uint16_t emit_jmp_if_zero(CompilerState *cs) {
    uint16_t br, patch;
    em8(cs, 0xC9); em16(cs, 0);         /* CMP #0 */
    br = br_begin(cs, 0xD0);            /* BNE skip_jmp */
    em8(cs, 0x4C);                      /* JMP target */
    patch = g_cg.pc;
    em16(cs, 0);
    br_end(br);
    return patch;
}

/* Emit prologue + built-in 65C816 runtime library at $02:0000 */
static void cg_init_prologue(CompilerState *cs) {
    uint16_t p_loop = 0, p1 = 0;
    (void)p_loop; (void)p1;

    if (CG_IS_FUZIX(cs)) {
        /* FUZIX 0x80A8 entry at $1010: E=0, DP=$0600, SP=$0FFF, PBR=u_page */
        em8(cs, 0xC2); em8(cs, 0x38);       /* REP #$38 (16-bit A/X/Y, binary) */
        em8(cs, 0x4B); em8(cs, 0xAB);       /* PHK ; PLB (DBR = u_page) */
        em8(cs, 0x64); em8(cs, DP_LAST_CR);
        em8(cs, 0x64); em8(cs, DP_IO_MODE);
        em8(cs, 0x64); em8(cs, DP_IO_EOF);
        em8(cs, 0x64); em8(cs, DP_IO_ERR);
        em8(cs, 0xA2);
        g_cg.bss_len_patch = g_cg.pc;
        em16(cs, 0);
        p1 = br_begin(cs, 0xF0);
        p_loop = g_cg.pc;
        em8(cs, 0xCA); em8(cs, 0xCA);
        em8(cs, 0x9E); em16(cs, CG_FUZIX_DATA_BASE);
        br_back(cs, 0xD0, p_loop);
        br_end(p1);
        /* Zero 8-slot FUZIX unit table ($E600..$E7FF) */
        em8(cs, 0xA2); em16(cs, CG_FUZIX_UNIT_SZ * CG_FUZIX_UNIT_SLOTS);
        p_loop = g_cg.pc;
        em8(cs, 0xCA); em8(cs, 0xCA);
        em8(cs, 0x9E); em16(cs, CG_FUZIX_UNIT_TBL);
        br_back(cs, 0xD0, p_loop);
        em8(cs, 0x20); g_cg.data_init_jsr_patch = g_cg.pc; em16(cs, 0);
        em8(cs, 0x20); g_cg.main_jsr_patch = g_cg.pc; em16(cs, 0);
        /* rt_exit: _exit(0) via FUZIX BRK #$00 */
        g_cg.rt_exit = g_cg.pc;
        em8(cs, 0xA2); em16(cs, 0x0000);    /* LDX #0 (status) */
        op_lda_imm(cs, FUZIX_SYS_EXIT);     /* LDA #0 (_exit)  */
        em8(cs, 0x00); em8(cs, 0x00);       /* BRK #$00        */
        return;
    }

    /* ---- 1. Entry Prologue ($02:0000) ---- */
    em8(cs, 0x18); em8(cs, 0xFB);       /* CLC ; XCE (native mode) */
    em8(cs, 0xC2); em8(cs, 0x38);       /* REP #$38 (16-bit A/X/Y, binary) */
    em8(cs, 0xBA);                      /* TSX (X = caller SP) */
    em8(cs, 0x7B); em8(cs, 0xA8);       /* TDC ; TAY (Y = caller DP) */
    op_lda_imm(cs, 0x0FFF); em8(cs, 0x1B); /* LDA #$0FFF ; TCS */
    op_lda_imm(cs, MATH_ROM_DP_BASE); em8(cs, 0x5B); /* LDA #$1000 ; TCD */
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
    em8(cs, 0x8B);                      /* PHB (caller DBR) */
    em8(cs, 0xA9); em8(cs, 0x02);       /* LDA #$02 */
    em8(cs, 0x48); em8(cs, 0xAB);       /* PHA ; PLB (DBR = $02) */
    em8(cs, 0x68); em8(cs, 0x85); em8(cs, DP_SAV_DBR); /* PLA ; STA dp:SAV_DBR */
    em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
    em8(cs, 0x86); em8(cs, DP_SAV_SP);  /* STX dp:SAV_SP */
    em8(cs, 0x84); em8(cs, DP_SAV_DP);  /* STY dp:SAV_DP */
    em8(cs, 0x64); em8(cs, DP_LAST_CR); /* STZ dp:LAST_CR */
    em8(cs, 0x64); em8(cs, DP_IO_MODE); /* STZ dp:IO_MODE (console default) */
    em8(cs, 0x64); em8(cs, DP_IO_EOF);  /* STZ dp:IO_EOF  */
    em8(cs, 0x64); em8(cs, DP_IO_ERR);  /* STZ dp:IO_ERR  */

    /* Zero static BSS ($02:8000 .. data_ptr) */
    em8(cs, 0xA2);                      /* LDX #bss_len (patched in cg_finalize) */
    g_cg.bss_len_patch = g_cg.pc;
    em16(cs, 0);
    p1 = br_begin(cs, 0xF0);            /* BEQ skip_zero */
    p_loop = g_cg.pc;
    em8(cs, 0xCA); em8(cs, 0xCA);       /* DEX ; DEX */
    em8(cs, 0x9E); em16(cs, CG_DATA_BASE); /* STZ $8000,X */
    br_back(cs, 0xD0, p_loop);          /* BNE p_loop */
    br_end(p1);

    /* JSR __data_init (patched in cg_finalize) */
    em8(cs, 0x20);
    g_cg.data_init_jsr_patch = g_cg.pc;
    em16(cs, 0);

    /* JSR MAIN (patched in cg_finalize) */
    em8(cs, 0x20);
    g_cg.main_jsr_patch = g_cg.pc;
    em16(cs, 0);

    /* ---- 2. rt_exit: Clean return to SD-DOS FCRUN_RET$ ---- */
    g_cg.rt_exit = g_cg.pc;
    em8(cs, 0xC2); em8(cs, 0x38);       /* REP #$38 */
    em8(cs, 0xA6); em8(cs, DP_SAV_SP);  /* LDX dp:SAV_SP */
    em8(cs, 0xA4); em8(cs, DP_SAV_DP);  /* LDY dp:SAV_DP */
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
    em8(cs, 0xA5); em8(cs, DP_SAV_DBR); /* LDA dp:SAV_DBR */
    em8(cs, 0x48); em8(cs, 0xAB);       /* PHA ; PLB */
    em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
    em8(cs, 0x8A); em8(cs, 0x1B);       /* TXA ; TCS */
    em8(cs, 0x98); em8(cs, 0x5B);       /* TYA ; TCD */
    op_lda_imm(cs, 0x0000);
    em8(cs, 0xE2); em8(cs, 0x30);       /* SEP #$30 */
    em8(cs, 0x6B);                      /* RTL */

}

static void cg_init_math(CompilerState *cs) {
    uint16_t p_loop = 0, p1 = 0, p2 = 0;
    (void)p_loop; (void)p1; (void)p2;
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) {
        /* ---- 2b. FUZIX rt_unit_putc (console fd=1, file CG_FUZIX_CUR_FD, or internal mode=3) ---- */
        g_cg.rt_unit_putc = g_cg.pc;
        {
            uint16_t br_not_if, br_cr, br_lf, br_clmp, br_nomax;
            uint16_t br_file_fd, br_do_wr, br_wr_ok;
            em8(cs, 0x48);                      /* PHA (save char) */
            op_lda_dp(cs, DP_IO_MODE);
            em8(cs, 0xC9); em16(cs, 0x0003u);
            br_not_if = br_begin(cs, 0xD0);     /* BNE not_internal */
            em8(cs, 0x68);                      /* PLA */
            em8(cs, 0x29); em16(cs, 0x00FFu);
            em8(cs, 0xC9); em16(cs, 0x000Du);
            br_cr = br_begin(cs, 0xF0);
            em8(cs, 0xC9); em16(cs, 0x000Au);
            br_lf = br_begin(cs, 0xF0);
            em8(cs, 0x5A);                      /* PHY */
            em8(cs, 0xA4); em8(cs, DP_IF_POS);
            em8(cs, 0xC4); em8(cs, DP_IF_LEN);
            br_clmp = br_begin(cs, 0xB0);
            em8(cs, 0xE2); em8(cs, 0x20);
            em8(cs, 0x91); em8(cs, DP_IF_PTR);
            em8(cs, 0xC2); em8(cs, 0x20);
            em8(cs, 0xE6); em8(cs, DP_IF_POS);
            op_lda_dp(cs, DP_IF_POS);
            op_cmp_dp(cs, DP_OUT_MAX);
            br_nomax = br_begin(cs, 0x90);
            op_sta_dp(cs, DP_OUT_MAX);
            br_end(br_nomax);
            br_end(br_clmp);
            em8(cs, 0x7A);                      /* PLY */
            br_end(br_cr);
            br_end(br_lf);
            em8(cs, 0x60);                      /* RTS */

            br_end(br_not_if);
            em8(cs, 0x68);                      /* PLA (char) */
            em8(cs, 0xDA); em8(cs, 0x5A);       /* PHX ; PHY */
            em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
            em8(cs, 0x8D); em16(cs, CG_FUZIX_IO_CH);
            em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
            op_lda_dp(cs, DP_IO_MODE);
            br_file_fd = br_begin(cs, 0xD0);    /* BNE use_file_fd */
            em8(cs, 0xA2); em16(cs, 0x0001u);   /* LDX #1 (stdout) */
            br_do_wr = br_begin(cs, 0x80);
            br_end(br_file_fd);
            em8(cs, 0xAE); em16(cs, CG_FUZIX_CUR_FD); /* LDX abs:CUR_FD */
            br_end(br_do_wr);
            em8(cs, 0xF4); em16(cs, 0x0001u);   /* PEA #1 (len) */
            em8(cs, 0xA0); em16(cs, CG_FUZIX_IO_CH);
            op_lda_imm(cs, FUZIX_SYS_WRITE);
            em8(cs, 0x00); em8(cs, 0x00);       /* BRK #$00 */
            em8(cs, 0x7A);                      /* PLY (drop len) */
            em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
            em8(cs, 0xE0); em16(cs, 0x0000u);   /* CPX #0 */
            br_wr_ok = br_begin(cs, 0xF0);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, DP_IO_ERR);
            br_end(br_wr_ok);
            em8(cs, 0x7A); em8(cs, 0xFA);       /* PLY ; PLX */
            em8(cs, 0x60);                      /* RTS */
        }

        /* ---- 2c. FUZIX rt_unit_getc (console fd=0, file CG_FUZIX_CUR_FD, or internal mode=3) ---- */
        g_cg.rt_unit_getc = g_cg.pc;
        {
            uint16_t br_not_if, br_eof_if, br_first_cr;
            uint16_t br_do_rd, br_ret_cr, br_file_fd, br_call_rd;
            uint16_t br_rd_err, br_rd_eof;
            op_lda_dp(cs, DP_IO_MODE);
            em8(cs, 0xC9); em16(cs, 0x0003u);
            br_not_if = br_begin(cs, 0xD0);     /* BNE not_internal */
            em8(cs, 0x5A);                      /* PHY */
            em8(cs, 0xA4); em8(cs, DP_IF_POS);
            em8(cs, 0xC4); em8(cs, DP_IF_LEN);
            br_eof_if = br_begin(cs, 0xB0);
            em8(cs, 0xE6); em8(cs, DP_IF_POS);
            em8(cs, 0xB1); em8(cs, DP_IF_PTR);
            em8(cs, 0x29); em16(cs, 0x00FFu);
            em8(cs, 0x7A);
            em8(cs, 0x60);
            br_end(br_eof_if);
            br_first_cr = br_begin(cs, 0xF0);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, DP_IO_EOF);
            br_end(br_first_cr);
            em8(cs, 0xE6); em8(cs, DP_IF_POS);
            op_lda_imm(cs, 0x000Du);
            em8(cs, 0x7A);
            em8(cs, 0x60);

            br_end(br_not_if);
            op_lda_dp(cs, DP_IO_EOF);
            br_do_rd = br_begin(cs, 0xF0);      /* BEQ do_read */
            em8(cs, 0xE6); em8(cs, DP_IO_EOF);
            op_lda_dp(cs, DP_IO_EOF);
            em8(cs, 0x29); em16(cs, 0x0001u);
            br_ret_cr = br_begin(cs, 0xF0);
            op_lda_imm(cs, 0x0030u);            /* '0' */
            em8(cs, 0x60);
            br_end(br_ret_cr);
            op_lda_imm(cs, 0x000Du);            /* CR */
            em8(cs, 0x60);

            br_end(br_do_rd);
            em8(cs, 0xDA); em8(cs, 0x5A);       /* PHX ; PHY */
            op_lda_dp(cs, DP_IO_MODE);
            br_file_fd = br_begin(cs, 0xD0);    /* BNE use_file_fd */
            em8(cs, 0xA2); em16(cs, 0x0000u);   /* LDX #0 (stdin) */
            br_call_rd = br_begin(cs, 0x80);
            br_end(br_file_fd);
            em8(cs, 0xAE); em16(cs, CG_FUZIX_CUR_FD);
            br_end(br_call_rd);
            em8(cs, 0xF4); em16(cs, 0x0001u);   /* PEA #1 (len) */
            em8(cs, 0xA0); em16(cs, CG_FUZIX_IO_CH);
            op_lda_imm(cs, FUZIX_SYS_READ);
            em8(cs, 0x00); em8(cs, 0x00);       /* BRK #$00 */
            em8(cs, 0x7A);                      /* PLY (drop len) */
            em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
            em8(cs, 0xE0); em16(cs, 0x0000u);   /* CPX #0 */
            br_rd_err = br_begin(cs, 0xD0);     /* BNE read_err */
            em8(cs, 0xC9); em16(cs, 0x0000u);   /* CMP #0 (bytes read) */
            br_rd_eof = br_begin(cs, 0xF0);     /* BEQ read_eof */
            em8(cs, 0x7A); em8(cs, 0xFA);       /* PLY ; PLX */
            op_lda_abs(cs, CG_FUZIX_IO_CH);
            em8(cs, 0x29); em16(cs, 0x00FFu);
            em8(cs, 0x60);

            br_end(br_rd_err);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, DP_IO_ERR);
            br_end(br_rd_eof);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, DP_IO_EOF);
            em8(cs, 0x7A); em8(cs, 0xFA);       /* PLY ; PLX */
            op_lda_imm(cs, 0x0030u);
            em8(cs, 0x60);
        }

        /* ---- 2d. FUZIX rt_fuzix_lookup_unit (stored in g_cg.rt_io_flush_to_in) ----
         * Input:  DP_T0 = unit_num + 1
         * Output: C=0 found (Y=DP_T3=slot offset 0..448); C=1 not found (Y=DP_T3=free or 0xFFFF) */
        g_cg.rt_io_flush_to_in = g_cg.pc;
        {
            uint16_t lp, br_hit, br_nz, br_have_free;
            op_lda_imm(cs, 0xFFFFu);
            op_sta_dp(cs, DP_T2);
            em8(cs, 0xA0); em16(cs, 0x0000u);   /* LDY #0 */
            lp = g_cg.pc;
            em8(cs, 0xB9); em16(cs, CG_FUZIX_UNIT_TBL);
            op_cmp_dp(cs, DP_T0);
            br_hit = br_begin(cs, 0xF0);        /* BEQ found */
            em8(cs, 0xC9); em16(cs, 0x0000u);
            br_nz = br_begin(cs, 0xD0);         /* BNE next */
            op_lda_dp(cs, DP_T2);
            em8(cs, 0xC9); em16(cs, 0xFFFFu);
            br_have_free = br_begin(cs, 0xD0);
            em8(cs, 0x84); em8(cs, DP_T2);      /* STY dp:T2 */
            br_end(br_have_free);
            br_end(br_nz);
            em8(cs, 0x98);                      /* TYA */
            em8(cs, 0x18);
            em8(cs, 0x69); em16(cs, CG_FUZIX_UNIT_SZ);
            em8(cs, 0xA8);                      /* TAY */
            em8(cs, 0xC0); em16(cs, CG_FUZIX_UNIT_SZ * CG_FUZIX_UNIT_SLOTS);
            br_back(cs, 0x90, lp);              /* BCC lp */
            op_lda_dp(cs, DP_T2);
            op_sta_dp(cs, DP_T3);
            em8(cs, 0xA8);                      /* TAY */
            em8(cs, 0x38);                      /* SEC */
            em8(cs, 0x60);                      /* RTS */
            br_end(br_hit);
            em8(cs, 0x84); em8(cs, DP_T3);      /* STY dp:T3 */
            em8(cs, 0x18);                      /* CLC */
            em8(cs, 0x60);                      /* RTS */
        }

        /* ---- 2e. FUZIX Bank $25 Math ROM register bridge (DP=$0600 <-> $00:1020..$00:102B) ----
         * Preemption-safe: FUZIX tricks.s saves/restores $00:1000..$00:105E per process,
         * and Bank $25 Math ROM runs Teensy HW FPU trampolines atomically under SEI/PLP. */
        g_cg.rt_mrom_in = g_cg.pc;
        em8(cs, 0x48);                                          /* PHA */
        op_lda_dp(cs, DP_A32_LO); em8(cs, 0x8F); em24(cs, 0x001020UL);
        op_lda_dp(cs, DP_A32_HI); em8(cs, 0x8F); em24(cs, 0x001022UL);
        op_lda_dp(cs, DP_B32_LO); em8(cs, 0x8F); em24(cs, 0x001024UL);
        op_lda_dp(cs, DP_B32_HI); em8(cs, 0x8F); em24(cs, 0x001026UL);
        em8(cs, 0x68);                                          /* PLA */
        em8(cs, 0x60);                                          /* RTS */

        g_cg.rt_mrom_out = g_cg.pc;
        em8(cs, 0x08);                                          /* PHP (preserve CMP flags) */
        em8(cs, 0x48);                                          /* PHA (preserve CMP A) */
        em8(cs, 0xC2); em8(cs, 0x30);                           /* REP #$30 */
        em8(cs, 0xAF); em24(cs, 0x001020UL); op_sta_dp(cs, DP_A32_LO);
        em8(cs, 0xAF); em24(cs, 0x001022UL); op_sta_dp(cs, DP_A32_HI);
        em8(cs, 0xAF); em24(cs, 0x001028UL); op_sta_dp(cs, DP_R32_LO);
        em8(cs, 0xAF); em24(cs, 0x00102AUL); op_sta_dp(cs, DP_R32_HI);
        em8(cs, 0x68);                                          /* PLA */
        em8(cs, 0x28);                                          /* PLP */
        em8(cs, 0x60);                                          /* RTS */
    } else
#endif /* FORT_TARGET_FUZIX */
    {
    /* ---- 2b. rt_unit_putc: Write byte in A to UART (DP_IO_MODE==0) or SD slot (1..2) ----
     * Preserves X and Y; guarantees M=0, X=0 on exit; latches C=1 errors in DP_IO_ERR. */
    g_cg.rt_unit_putc = g_cg.pc;
    {
        uint16_t br_file, br_ok;
        em8(cs, 0x48);                      /* PHA (save 16-bit A) */
        op_lda_dp(cs, DP_IO_MODE);
        br_file = br_begin(cs, 0xD0);       /* BNE file_out */
        em8(cs, 0x68);                      /* PLA */
        op_jsl(cs, VEC_UART_PUTC);
        em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 (ensure M=0, X=0) */
        em8(cs, 0x60);                      /* RTS */
        br_end(br_file);
        em8(cs, 0xC9); em16(cs, 0x0003);    /* CMP #3 (internal file / line buf) */
        {
            uint16_t br_sd = br_begin(cs, 0xD0);
            uint16_t br_cr, br_lf, br_clmp, br_nomax;
            em8(cs, 0x68);                  /* PLA (char) */
            em8(cs, 0x29); em16(cs, 0x00FF);
            em8(cs, 0xC9); em16(cs, 0x000D);
            br_cr = br_begin(cs, 0xF0);
            em8(cs, 0xC9); em16(cs, 0x000A);
            br_lf = br_begin(cs, 0xF0);
            em8(cs, 0x5A);                  /* PHY (preserve Y) */
            em8(cs, 0xA4); em8(cs, DP_IF_POS);
            em8(cs, 0xC4); em8(cs, DP_IF_LEN);
            br_clmp = br_begin(cs, 0xB0);   /* BCS clamp */
            em8(cs, 0xE2); em8(cs, 0x20);   /* SEP #$20 */
            em8(cs, 0x91); em8(cs, DP_IF_PTR); /* STA (dp:IF_PTR),Y */
            em8(cs, 0xC2); em8(cs, 0x20);   /* REP #$20 */
            em8(cs, 0xE6); em8(cs, DP_IF_POS);
            op_lda_dp(cs, DP_IF_POS);
            op_cmp_dp(cs, DP_OUT_MAX);
            br_nomax = br_begin(cs, 0x90);  /* BCC nomax */
            op_sta_dp(cs, DP_OUT_MAX);
            br_end(br_nomax);
            br_end(br_clmp);
            em8(cs, 0x7A);                  /* PLY */
            br_end(br_cr);
            br_end(br_lf);
            em8(cs, 0x60);                  /* RTS */
            br_end(br_sd);
        }
        em8(cs, 0x3A);                      /* DEC A (mode 1->slot 0, mode 2->slot 1) */
        em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 (8-bit A; X/Y stay 16-bit) */
        em8(cs, 0x8F); em8(cs, (uint8_t)(FORT_SD_ACTIVE_FD & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_ACTIVE_FD >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_ACTIVE_FD >> 16) & 0xFFu));                /* STA long:SD_ACTIVE_FD */
        em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 (16-bit A) */
        em8(cs, 0x68);                      /* PLA (restore char) */
        em8(cs, 0x29); em16(cs, 0x00FF);    /* AND #$00FF */
        op_jsl_sddos(cs, VEC_SD_WRITE_BYTE);
        em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 (Carry preserved!) */
        br_ok = br_begin(cs, 0x90);         /* BCC ok */
        op_lda_imm(cs, 1);
        op_sta_dp(cs, DP_IO_ERR);
        br_end(br_ok);
        em8(cs, 0x60);                      /* RTS */
    }

    /* ---- 2c. rt_unit_getc: Read byte into A (0x0000..0x00FF) from UART or SD slot ----
     * Preserves X and Y; guarantees M=0, X=0 and clean high byte of A on exit.
     * On SD-DOS EOF (C=1), sets DP_IO_EOF >= 1 and alternates '0' / CR so neither
     * list-directed whitespace loops nor fixed-width FORMAT loops can ever hang. */
    g_cg.rt_unit_getc = g_cg.pc;
    {
        uint16_t br_file, br_do_read, br_ret_cr, br_hit_eof;
        op_lda_dp(cs, DP_IO_MODE);
        br_file = br_begin(cs, 0xD0);       /* BNE file_in */
        op_jsl(cs, VEC_UART_GETC);
        em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
        em8(cs, 0x29); em16(cs, 0x00FF);    /* AND #$00FF */
        em8(cs, 0x60);                      /* RTS */

        br_end(br_file);
        em8(cs, 0xC9); em16(cs, 0x0003);    /* CMP #3 (internal file) */
        {
            uint16_t br_sd_in = br_begin(cs, 0xD0);
            uint16_t br_eof_if, br_first_cr;
            em8(cs, 0x5A);                  /* PHY */
            em8(cs, 0xA4); em8(cs, DP_IF_POS);
            em8(cs, 0xC4); em8(cs, DP_IF_LEN);
            br_eof_if = br_begin(cs, 0xB0); /* BCS >= len */
            em8(cs, 0xE6); em8(cs, DP_IF_POS);
            em8(cs, 0xB1); em8(cs, DP_IF_PTR); /* LDA (dp:IF_PTR),Y */
            em8(cs, 0x29); em16(cs, 0x00FF);
            em8(cs, 0x7A);                  /* PLY */
            em8(cs, 0x60);                  /* RTS */
            br_end(br_eof_if);
            br_first_cr = br_begin(cs, 0xF0); /* BEQ == len -> first CR */
            op_lda_imm(cs, 0x0001);
            op_sta_dp(cs, DP_IO_EOF);
            br_end(br_first_cr);
            em8(cs, 0xE6); em8(cs, DP_IF_POS);
            op_lda_imm(cs, 0x000D);
            em8(cs, 0x7A);                  /* PLY */
            em8(cs, 0x60);                  /* RTS */
            br_end(br_sd_in);
        }
        op_lda_dp(cs, DP_IO_EOF);
        br_do_read = br_begin(cs, 0xF0);    /* BEQ do_read */
        em8(cs, 0xE6); em8(cs, DP_IO_EOF);  /* INC dp:IO_EOF (1->2->3->4...) */
        op_lda_dp(cs, DP_IO_EOF);
        em8(cs, 0x29); em16(cs, 0x0001);    /* AND #$0001 */
        br_ret_cr = br_begin(cs, 0xF0);     /* BEQ ret_cr (2nd, 4th... call) */
        op_lda_imm(cs, 0x0030);             /* '0' */
        em8(cs, 0x60);                      /* RTS */
        br_end(br_ret_cr);
        op_lda_imm(cs, 0x000D);             /* CR */
        em8(cs, 0x60);                      /* RTS */

        br_end(br_do_read);
        op_lda_dp(cs, DP_IO_MODE);
        em8(cs, 0x3A);                      /* DEC A (mode 1->slot 0, mode 2->slot 1) */
        em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
        em8(cs, 0x8F); em8(cs, (uint8_t)(FORT_SD_ACTIVE_FD & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_ACTIVE_FD >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_ACTIVE_FD >> 16) & 0xFFu));                /* STA long:SD_ACTIVE_FD */
        em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
        op_jsl_sddos(cs, VEC_SD_READ_BYTE);
        em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 (Carry preserved!) */
        br_hit_eof = br_begin(cs, 0xB0);    /* BCS hit_eof */
        em8(cs, 0x29); em16(cs, 0x00FF);    /* AND #$00FF (scrub B byte!) */
        em8(cs, 0x60);                      /* RTS */

        br_end(br_hit_eof);
        op_lda_imm(cs, 1);
        op_sta_dp(cs, DP_IO_EOF);
        op_lda_imm(cs, 0x0030);             /* First EOF call returns '0', next returns CR */
        em8(cs, 0x60);                      /* RTS */
    }

    /* ---- 2d. Logical unit table (2 SD-DOS slots * 20 bytes = 40 bytes, zero = free) ---- */
    g_cg.unit_tbl_off = g_cg.pc;
    {
        int k;
        for (k = 0; k < 40; k++) em8(cs, 0x00);
    }

    /* ---- 2e. Shared Step 6 positioning helpers (keeps user .PGZ small) ---- */
    /* Helper: write A (16-bit) to SD_CMD_BUF+0, X (16-bit) to SD_CMD_BUF+2, Y-lo (8-bit) to SD_CMD_BUF+4,
     * then call VEC_SD_SEEK via op_jsl_sddos. Preserves Carry from VEC_SD_SEEK on return. */
    g_cg.rt_io_seek_zero = g_cg.pc;
    {
        uint16_t p_do_seek;
        op_lda_imm(cs, 0x0000);
        em8(cs, 0xA2); em16(cs, 0x0000);    /* LDX #$0000 */
        em8(cs, 0xA0); em16(cs, 0x0000);    /* LDY #$0000 (SEEK_SET) */
        p_do_seek = br_begin(cs, 0x80);     /* BRA do_seek */

        g_cg.rt_io_seek_end = g_cg.pc;
        op_lda_imm(cs, 0x0000);
        em8(cs, 0xA2); em16(cs, 0x0000);    /* LDX #$0000 */
        em8(cs, 0xA0); em16(cs, 0x0002);    /* LDY #$0002 (SEEK_END) */

        br_end(p_do_seek);
        em8(cs, 0x8F);
        em8(cs, (uint8_t)(FORT_SD_CMD_BUF & 0xFFu));
        em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 8) & 0xFFu));
        em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 16) & 0xFFu));
        em8(cs, 0x8A);                      /* TXA */
        em8(cs, 0x8F);
        em8(cs, (uint8_t)((FORT_SD_CMD_BUF + 2u) & 0xFFu));
        em8(cs, (uint8_t)(((FORT_SD_CMD_BUF + 2u) >> 8) & 0xFFu));
        em8(cs, (uint8_t)(((FORT_SD_CMD_BUF + 2u) >> 16) & 0xFFu));
        em8(cs, 0x98);                      /* TYA */
        em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
        em8(cs, 0x8F);
        em8(cs, (uint8_t)((FORT_SD_CMD_BUF + 4u) & 0xFFu));
        em8(cs, (uint8_t)(((FORT_SD_CMD_BUF + 4u) >> 8) & 0xFFu));
        em8(cs, (uint8_t)(((FORT_SD_CMD_BUF + 4u) >> 16) & 0xFFu));
        em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
        op_jsl_sddos(cs, VEC_SD_SEEK);
        em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 (preserves C!) */
        em8(cs, 0x60);                      /* RTS */
    }

    }

    /* ---- 3. rt_mul16: A = DP_T1 * DP_T0 (16x16->16) ---- */
    g_cg.rt_mul16 = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_T2);      /* STZ dp:T2 */
    em8(cs, 0xA2); em16(cs, 16);        /* LDX #16 */
    p_loop = g_cg.pc;
    em8(cs, 0x46); em8(cs, DP_T0);      /* LSR dp:T0 */
    p1 = br_begin(cs, 0x90);            /* BCC skip_add */
    op_clc(cs);
    op_lda_dp(cs, DP_T2);
    op_adc_dp(cs, DP_T1);
    op_sta_dp(cs, DP_T2);
    br_end(p1);
    em8(cs, 0x06); em8(cs, DP_T1);      /* ASL dp:T1 */
    em8(cs, 0xCA);                      /* DEX */
    br_back(cs, 0xD0, p_loop);          /* BNE p_loop */
    op_lda_dp(cs, DP_T2);
    op_rts(cs);

    /* ---- 4. rt_divmod16: Signed DP_T1 / DP_T0 -> quot in A, rem in DP_T2 ---- */
    g_cg.rt_divmod16 = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_NEG);     /* STZ dp:NEG */
    em8(cs, 0x64); em8(cs, DP_T3);      /* STZ dp:T3 */
    op_lda_dp(cs, DP_T1);
    p1 = br_begin(cs, 0x10);            /* BPL t1_pos */
    em8(cs, 0xE6); em8(cs, DP_NEG);
    em8(cs, 0xE6); em8(cs, DP_T3);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    op_sta_dp(cs, DP_T1);
    br_end(p1);

    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0x10);            /* BPL t0_pos */
    em8(cs, 0xE6); em8(cs, DP_NEG);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    op_sta_dp(cs, DP_T0);
    br_end(p1);

    /* Unsigned restoring division: T1 / T0 -> quot in T1, rem in T2 */
    em8(cs, 0x64); em8(cs, DP_T2);
    em8(cs, 0xA2); em16(cs, 16);
    p_loop = g_cg.pc;
    em8(cs, 0x06); em8(cs, DP_T1);
    em8(cs, 0x26); em8(cs, DP_T2);
    op_lda_dp(cs, DP_T2);
    op_sec(cs);
    op_sbc_dp(cs, DP_T0);
    p1 = br_begin(cs, 0x90);            /* BCC no_sub */
    op_sta_dp(cs, DP_T2);
    em8(cs, 0xE6); em8(cs, DP_T1);
    br_end(p1);
    em8(cs, 0xCA);
    br_back(cs, 0xD0, p_loop);

    /* Negate remainder if dividend was negative */
    op_lda_dp(cs, DP_T3);
    p1 = br_begin(cs, 0xF0);            /* BEQ rem_pos */
    op_lda_dp(cs, DP_T2);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    op_sta_dp(cs, DP_T2);
    br_end(p1);

    /* Negate quotient if signs differed */
    op_lda_dp(cs, DP_NEG);
    em8(cs, 0x29); em16(cs, 0x0001);
    p1 = br_begin(cs, 0xF0);            /* BEQ quot_pos */
    op_lda_dp(cs, DP_T1);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    op_rts(cs);
    br_end(p1);
    op_lda_dp(cs, DP_T1);
    op_rts(cs);

    /* ---- 5. rt_pow16: A = DP_T1 ** DP_T0 ---- */
    g_cg.rt_pow16 = g_cg.pc;
    op_lda_dp(cs, DP_T1);
    op_sta_dp(cs, DP_T3);
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0x10);            /* BPL exp_nonneg */
    op_lda_imm(cs, 0);
    op_rts(cs);
    br_end(p1);
    op_sta_dp(cs, DP_NEG);
    op_lda_imm(cs, 1);
    p_loop = g_cg.pc;
    op_pha(cs);
    op_lda_dp(cs, DP_NEG);
    p2 = br_begin(cs, 0xF0);            /* BEQ pow_done */
    em8(cs, 0xC6); em8(cs, DP_NEG);
    op_pla(cs);
    op_sta_dp(cs, DP_T1);
    op_lda_dp(cs, DP_T3);
    op_sta_dp(cs, DP_T0);
    op_jsr(cs, g_cg.rt_mul16);
    br_back(cs, 0x80, p_loop);          /* BRA p_loop */
    br_end(p2);
    op_pla(cs);
    op_rts(cs);

}

static void cg_init_basic_io(CompilerState *cs) {
    uint16_t p_loop = 0, p1 = 0, p2 = 0, p3 = 0, p4 = 0;
    (void)p_loop; (void)p1; (void)p2; (void)p3; (void)p4;
    /* ---- 6. rt_print_str: A = 16-bit addr in Bank $02 of NUL-terminated string ---- */
    g_cg.rt_print_str = g_cg.pc;
    op_sta_dp(cs, DP_PTR);
    p_loop = g_cg.pc;
    op_lda_ind(cs, DP_PTR);
    em8(cs, 0x29); em16(cs, 0x00FF);
    p1 = br_begin(cs, 0xF0);            /* BEQ str_done */
    { op_jsr(cs, g_cg.rt_unit_putc); };
    em8(cs, 0xE6); em8(cs, DP_PTR);
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    op_rts(cs);

    /* ---- 7. rt_print_nl: Print CR + LF ---- */
    g_cg.rt_print_nl = g_cg.pc;
    op_lda_imm(cs, '\r');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_lda_imm(cs, '\n');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_rts(cs);

    /* ---- 8. rt_print_bool: Print " T" or " F" ---- */
    g_cg.rt_print_bool = g_cg.pc;
    op_pha(cs);
    op_lda_imm(cs, ' ');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_pla(cs);
    p1 = br_begin(cs, 0xF0);            /* BEQ print_F */
    op_lda_imm(cs, 'T');
    p2 = br_begin(cs, 0x80);            /* BRA emit_ch */
    br_end(p1);
    op_lda_imm(cs, 'F');
    br_end(p2);
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_rts(cs);

    /* ---- 9. rt_print_i16: Leading space + signed decimal 16-bit int in A ---- */
    /* Uses DP_T3 for digit count (immune to any X/Y clobber inside VEC_UART_PUTC) */
    g_cg.rt_print_i16 = g_cg.pc;
    op_pha(cs);
    op_lda_imm(cs, ' ');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_pla(cs);
    p1 = br_begin(cs, 0x10);            /* BPL is_pos */
    op_pha(cs);
    op_lda_imm(cs, '-');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_pla(cs);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);                      /* -32768 stays $8000 = 32768u */
    br_end(p1);

    op_sta_dp(cs, DP_T1);
    em8(cs, 0x64); em8(cs, DP_T3);      /* STZ dp:T3 (digit count = 0) */
    p_loop = g_cg.pc;
    /* Unsigned T1 / 10 -> quot in T1, rem in T2 */
    em8(cs, 0x64); em8(cs, DP_T2);
    em8(cs, 0xA2); em16(cs, 16);
    p2 = g_cg.pc;
    em8(cs, 0x06); em8(cs, DP_T1);
    em8(cs, 0x26); em8(cs, DP_T2);
    op_lda_dp(cs, DP_T2);
    op_sec(cs);
    em8(cs, 0xE9); em16(cs, 10);
    p3 = br_begin(cs, 0x90);            /* BCC no_sub10 */
    op_sta_dp(cs, DP_T2);
    em8(cs, 0xE6); em8(cs, DP_T1);
    br_end(p3);
    em8(cs, 0xCA);
    br_back(cs, 0xD0, p2);

    op_lda_dp(cs, DP_T2);
    op_clc(cs);
    em8(cs, 0x69); em16(cs, '0');
    op_pha(cs);
    em8(cs, 0xE6); em8(cs, DP_T3);      /* INC dp:T3 */
    op_lda_dp(cs, DP_T1);
    br_back(cs, 0xD0, p_loop);

    /* Pop and emit DP_T3 digits */
    p4 = g_cg.pc;
    op_pla(cs);
    { op_jsr(cs, g_cg.rt_unit_putc); };
    em8(cs, 0xC6); em8(cs, DP_T3);      /* DEC dp:T3 */
    br_back(cs, 0xD0, p4);
    op_rts(cs);

    /* ---- 10. rt_read_i16: Read signed 16-bit integer from UART into A ---- */
    g_cg.rt_read_i16 = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_NEG);
    em8(cs, 0x64); em8(cs, DP_T3);
    p_loop = g_cg.pc;
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    em8(cs, 0xC9); em16(cs, ' ');  br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, '\r'); br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, '\n'); br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, ',');  br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, '-');
    p1 = br_begin(cs, 0xD0);            /* BNE not_minus */
    em8(cs, 0xE6); em8(cs, DP_NEG);
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    br_end(p1);

    p2 = g_cg.pc;
    op_sec(cs);
    em8(cs, 0xE9); em16(cs, '0');
    p3 = br_begin(cs, 0x90);            /* BCC read_done */
    em8(cs, 0xC9); em16(cs, 10);
    p4 = br_begin(cs, 0xB0);            /* BCS read_done */
    op_pha(cs);
    op_lda_dp(cs, DP_T3);
    op_sta_dp(cs, DP_T1);
    op_lda_imm(cs, 10);
    op_sta_dp(cs, DP_T0);
    op_jsr(cs, g_cg.rt_mul16);
    op_sta_dp(cs, DP_T3);
    op_pla(cs);
    op_clc(cs);
    op_adc_dp(cs, DP_T3);
    op_sta_dp(cs, DP_T3);
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    br_back(cs, 0x80, p2);
    br_end(p3);
    br_end(p4);
    op_lda_dp(cs, DP_T3);
    em8(cs, 0xA6); em8(cs, DP_NEG);
    p1 = br_begin(cs, 0xF0);            /* BEQ ret_pos */
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    br_end(p1);
    op_rts(cs);

}

static void cg_init_char_ops(CompilerState *cs) {
    uint16_t p_loop = 0, p1 = 0, p2 = 0, p3 = 0, p4 = 0;
    (void)p_loop; (void)p1; (void)p2; (void)p3; (void)p4;
    /* ---- 11. rt_str_copy: Overlap-safe copy (SPTR1,SLEN1) -> (SPTR0,SLEN0) with space-pad ---- */
    g_cg.rt_str_copy = g_cg.pc;
    em8(cs, 0xE2); em8(cs, 0x20);          /* SEP #$20 (8-bit A, 16-bit X/Y) */
    em8(cs, 0xA0); em16(cs, 0);            /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0xC4); em8(cs, DP_SLEN0);      /* CPY dp:SLEN0 */
    p1 = br_begin(cs, 0xB0);               /* BCS copy_p2 */
    em8(cs, 0xC4); em8(cs, DP_SLEN1);      /* CPY dp:SLEN1 */
    p2 = br_begin(cs, 0xB0);               /* BCS copy_p2 */
    em8(cs, 0xB1); em8(cs, DP_SPTR1);      /* LDA (dp:SPTR1),Y */
    em8(cs, 0x99); em16(cs, CG_EFF_STR_TMP(cs));   /* STA CG_EFF_STR_TMP(cs),Y */
    em8(cs, 0xC8);                         /* INY */
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    br_end(p2);

    em8(cs, 0xA0); em16(cs, 0);            /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0xC4); em8(cs, DP_SLEN0);      /* CPY dp:SLEN0 */
    p1 = br_begin(cs, 0xB0);               /* BCS copy_done */
    em8(cs, 0xC4); em8(cs, DP_SLEN1);      /* CPY dp:SLEN1 */
    p2 = br_begin(cs, 0xB0);               /* BCS pad_sp */
    em8(cs, 0xB9); em16(cs, CG_EFF_STR_TMP(cs));   /* LDA CG_EFF_STR_TMP(cs),Y */
    p3 = br_begin(cs, 0x80);               /* BRA store_ch */
    br_end(p2);
    em8(cs, 0xA9); em8(cs, ' ');           /* LDA #' ' */
    br_end(p3);
    em8(cs, 0x91); em8(cs, DP_SPTR0);      /* STA (dp:SPTR0),Y */
    em8(cs, 0xC8);                         /* INY */
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    em8(cs, 0xC2); em8(cs, 0x20);          /* REP #$20 */
    op_rts(cs);

    /* ---- 12. rt_str_cmp: Blank-padded compare (SPTR1,SLEN1) vs (SPTR0,SLEN0) -> -1, 0, +1 ---- */
    g_cg.rt_str_cmp = g_cg.pc;
    em8(cs, 0xE2); em8(cs, 0x20);          /* SEP #$20 */
    em8(cs, 0xA0); em16(cs, 0);            /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0xC4); em8(cs, DP_SLEN1);
    p1 = br_begin(cs, 0x90);               /* BCC cmp_go */
    em8(cs, 0xC4); em8(cs, DP_SLEN0);
    p2 = br_begin(cs, 0xB0);               /* BCS cmp_eq */
    br_end(p1);

    em8(cs, 0xC4); em8(cs, DP_SLEN1);
    p1 = br_begin(cs, 0xB0);               /* BCS lhs_sp */
    em8(cs, 0xB1); em8(cs, DP_SPTR1);
    p3 = br_begin(cs, 0x80);
    br_end(p1);
    em8(cs, 0xA9); em8(cs, ' ');
    br_end(p3);
    em8(cs, 0x85); em8(cs, DP_T0);

    em8(cs, 0xC4); em8(cs, DP_SLEN0);
    p1 = br_begin(cs, 0xB0);               /* BCS rhs_sp */
    em8(cs, 0xB1); em8(cs, DP_SPTR0);
    p3 = br_begin(cs, 0x80);
    br_end(p1);
    em8(cs, 0xA9); em8(cs, ' ');
    br_end(p3);
    em8(cs, 0x85); em8(cs, DP_T1);

    em8(cs, 0xA5); em8(cs, DP_T0);
    em8(cs, 0xC5); em8(cs, DP_T1);         /* LHS - RHS */
    p1 = br_begin(cs, 0xF0);               /* BEQ next_y */
    p3 = br_begin(cs, 0xB0);               /* BCS lhs_gt */
    em8(cs, 0xC2); em8(cs, 0x20);
    op_lda_imm(cs, 0xFFFF);
    op_rts(cs);
    br_end(p3);
    em8(cs, 0xC2); em8(cs, 0x20);
    op_lda_imm(cs, 0x0001);
    op_rts(cs);

    br_end(p1);
    em8(cs, 0xC8);
    br_back(cs, 0x80, p_loop);

    br_end(p2);
    em8(cs, 0xC2); em8(cs, 0x20);
    op_lda_imm(cs, 0x0000);
    op_rts(cs);

    /* ---- 13. rt_print_chars: Print DP_SLEN0 bytes from DP_SPTR0 (immune to X/Y clobber) ---- */
    g_cg.rt_print_chars = g_cg.pc;
    p_loop = g_cg.pc;
    op_lda_dp(cs, DP_SLEN0);
    p1 = br_begin(cs, 0xF0);
    em8(cs, 0xC6); em8(cs, DP_SLEN0);
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xB2); em8(cs, DP_SPTR0);      /* LDA (dp:SPTR0) */
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0x29); em16(cs, 0x00FF);
    { op_jsr(cs, g_cg.rt_unit_putc); };
    em8(cs, 0xE6); em8(cs, DP_SPTR0);
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    op_rts(cs);

    /* ---- 14. rt_print_spaces: Emit DP_T0 spaces ---- */
    g_cg.rt_print_spaces = g_cg.pc;
    p_loop = g_cg.pc;
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xF0);
    em8(cs, 0xC6); em8(cs, DP_T0);
    op_lda_imm(cs, ' ');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    op_rts(cs);

    /* ---- 15. rt_read_chars: List-directed READ * into (SPTR0, SLEN0) ---- */
    g_cg.rt_read_chars = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_NEG);        /* quote flag */
    em8(cs, 0x64); em8(cs, DP_T3);         /* stored count */
    p_loop = g_cg.pc;
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    em8(cs, 0xC9); em16(cs, 0x0020); br_back(cs, 0xF0, p_loop); /* ' '  */
    em8(cs, 0xC9); em16(cs, 0x000D); br_back(cs, 0xF0, p_loop); /* CR   */
    em8(cs, 0xC9); em16(cs, 0x000A); br_back(cs, 0xF0, p_loop); /* LF   */
    em8(cs, 0xC9); em16(cs, 0x002C); br_back(cs, 0xF0, p_loop); /* ','  */
    em8(cs, 0xC9); em16(cs, 0x0027);                            /* '\'' */
    p1 = br_begin(cs, 0xD0);               /* BNE unquoted */
    op_sta_dp(cs, DP_NEG);
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    br_end(p1);

    p2 = g_cg.pc;
    op_sta_dp(cs, DP_T0);
    op_lda_dp(cs, DP_NEG);
    p1 = br_begin(cs, 0xF0);               /* BEQ chk_unq */
    op_lda_dp(cs, DP_T0);
    op_cmp_dp(cs, DP_NEG);
    p3 = br_begin(cs, 0xF0);               /* BEQ pad_rest */
    p4 = br_begin(cs, 0x80);               /* BRA store_c */
    br_end(p1);
    op_lda_dp(cs, DP_T0);
    em8(cs, 0xC9); em16(cs, 0x0020); p1 = br_begin(cs, 0xF0);
    em8(cs, 0xC9); em16(cs, 0x000D); { uint16_t b_cr = br_begin(cs, 0xF0);
    em8(cs, 0xC9); em16(cs, 0x000A); { uint16_t b_lf = br_begin(cs, 0xF0);
    em8(cs, 0xC9); em16(cs, 0x002C); { uint16_t b_cm = br_begin(cs, 0xF0);
    br_end(p4);

    op_lda_dp(cs, DP_T3);
    op_cmp_dp(cs, DP_SLEN0);
    {
        uint16_t b_sk = br_begin(cs, 0xB0);
        em8(cs, 0xE2); em8(cs, 0x20);
        em8(cs, 0xA5); em8(cs, DP_T0);
        em8(cs, 0x92); em8(cs, DP_SPTR0);  /* STA (dp:SPTR0) */
        em8(cs, 0xC2); em8(cs, 0x20);
        em8(cs, 0xE6); em8(cs, DP_SPTR0);
        em8(cs, 0xE6); em8(cs, DP_T3);
        br_end(b_sk);
    }
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    br_back(cs, 0x80, p2);

    br_end(p3); br_end(p1); br_end(b_cr); br_end(b_lf); br_end(b_cm); }}}
    p_loop = g_cg.pc;
    op_lda_dp(cs, DP_T3);
    op_cmp_dp(cs, DP_SLEN0);
    p1 = br_begin(cs, 0xB0);
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xA9); em8(cs, 0x20);
    em8(cs, 0x92); em8(cs, DP_SPTR0);
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xE6); em8(cs, DP_SPTR0);
    em8(cs, 0xE6); em8(cs, DP_T3);
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    op_rts(cs);

}

static void cg_init_fmt_io(CompilerState *cs) {
    uint16_t p_loop = 0, p1 = 0, p2 = 0, p3 = 0, p4 = 0;
    (void)p_loop; (void)p1; (void)p2; (void)p3; (void)p4;
    /* ---- 16. rt_read_line: Buffer one UART record into CG_EFF_LINE_BUF(cs) ---- */
    g_cg.rt_read_line = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_FLEN);
    em8(cs, 0x64); em8(cs, DP_FCOL);
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    em8(cs, 0xA6); em8(cs, DP_LAST_CR);
    em8(cs, 0x64); em8(cs, DP_LAST_CR);
    p1 = br_begin(cs, 0xF0);
    em8(cs, 0xC9); em16(cs, 0x000A);       /* LF after previous CR? */
    p2 = br_begin(cs, 0xD0);
    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    br_end(p1);
    br_end(p2);

    p_loop = g_cg.pc;
    em8(cs, 0xC9); em16(cs, 0x000D);       /* CR */
    p1 = br_begin(cs, 0xD0);
    em8(cs, 0xE6); em8(cs, DP_LAST_CR);
    op_rts(cs);
    br_end(p1);
    em8(cs, 0xC9); em16(cs, 0x000A);       /* LF */
    p1 = br_begin(cs, 0xD0);
    op_rts(cs);
    br_end(p1);

    em8(cs, 0xA4); em8(cs, DP_FLEN);
    em8(cs, 0xC0); em16(cs, 250);
    p1 = br_begin(cs, 0xB0);
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0x99); em16(cs, CG_EFF_LINE_BUF(cs));
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xE6); em8(cs, DP_FLEN);
    br_end(p1);

    { op_jsr(cs, g_cg.rt_unit_getc); };
    em8(cs, 0x29); em16(cs, 0x00FF);
    br_back(cs, 0x80, p_loop);

    /* ---- 17. rt_line_getc: Next char of buffered record (or ' ' past EOL) -> A ---- */
    g_cg.rt_line_getc = g_cg.pc;
    em8(cs, 0xA4); em8(cs, DP_FCOL);
    em8(cs, 0xC4); em8(cs, DP_FLEN);
    p1 = br_begin(cs, 0xB0);
    em8(cs, 0xE6); em8(cs, DP_FCOL);
    em8(cs, 0xB9); em16(cs, CG_EFF_LINE_BUF(cs));
    em8(cs, 0x29); em16(cs, 0x00FF);
    op_rts(cs);
    br_end(p1);
    op_lda_imm(cs, ' ');
    op_rts(cs);

    /* ---- 18. rt_print_i16_w: Print signed A in width DP_T0, min digits DP_FMODE ---- */
    g_cg.rt_print_i16_w = g_cg.pc;
    op_sta_dp(cs, DP_T1);
    em8(cs, 0x64); em8(cs, DP_NEG);
    em8(cs, 0x64); em8(cs, DP_T3);         /* digit count d = 0 */

    /* Normalize DP_FMODE == 255 -> 1 */
    op_lda_dp(cs, DP_FMODE);
    em8(cs, 0xC9); em16(cs, 255);
    p1 = br_begin(cs, 0xD0);
    op_lda_imm(cs, 1);
    op_sta_dp(cs, DP_FMODE);
    br_end(p1);

    /* Check Iw.0 with value == 0 -> emit w spaces */
    op_lda_dp(cs, DP_T1);
    p1 = br_begin(cs, 0xD0);               /* BNE non_zero */
    op_lda_dp(cs, DP_FMODE);
    p2 = br_begin(cs, 0xD0);               /* BNE m_nonzero */
    op_jmp_base(cs, RT_ID_PRINT_SPACES);
    br_end(p1);
    br_end(p2);

    op_lda_dp(cs, DP_T1);
    p1 = br_begin(cs, 0x10);               /* BPL val_pos */
    em8(cs, 0xE6); em8(cs, DP_NEG);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    op_sta_dp(cs, DP_T1);
    br_end(p1);

    /* Push decimal digits onto stack, count in DP_T3 */
    p_loop = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_T2);
    em8(cs, 0xA2); em16(cs, 16);
    p2 = g_cg.pc;
    em8(cs, 0x06); em8(cs, DP_T1);
    em8(cs, 0x26); em8(cs, DP_T2);
    op_lda_dp(cs, DP_T2);
    op_sec(cs);
    em8(cs, 0xE9); em16(cs, 10);
    p3 = br_begin(cs, 0x90);
    op_sta_dp(cs, DP_T2);
    em8(cs, 0xE6); em8(cs, DP_T1);
    br_end(p3);
    em8(cs, 0xCA);
    br_back(cs, 0xD0, p2);

    op_lda_dp(cs, DP_T2);
    op_clc(cs);
    em8(cs, 0x69); em16(cs, '0');
    op_pha(cs);
    em8(cs, 0xE6); em8(cs, DP_T3);
    op_lda_dp(cs, DP_T1);
    br_back(cs, 0xD0, p_loop);

    /* DP_T1 = leading zeros = (DP_FMODE > DP_T3) ? (DP_FMODE - DP_T3) : 0 */
    em8(cs, 0x64); em8(cs, DP_T1);
    op_lda_dp(cs, DP_FMODE);
    op_cmp_dp(cs, DP_T3);
    p1 = br_begin(cs, 0x90);               /* BCC no_lz */
    op_sec(cs);
    op_sbc_dp(cs, DP_T3);
    op_sta_dp(cs, DP_T1);
    br_end(p1);

    /* DP_T2 = needed = DP_T3 + DP_T1 + DP_NEG */
    op_lda_dp(cs, DP_T3);
    op_clc(cs);
    op_adc_dp(cs, DP_T1);
    op_clc(cs);
    op_adc_dp(cs, DP_NEG);
    op_sta_dp(cs, DP_T2);

    op_lda_dp(cs, DP_T0);                  /* width w */
    op_cmp_dp(cs, DP_T2);
    p1 = br_begin(cs, 0xB0);               /* BCS fits_ok */

    /* Width overflow: discard DP_T3 pushed digits and emit w '*' chars */
    p2 = g_cg.pc;
    op_pla(cs);
    em8(cs, 0xC6); em8(cs, DP_T3);
    br_back(cs, 0xD0, p2);
    p2 = g_cg.pc;
    op_lda_dp(cs, DP_T0);
    p3 = br_begin(cs, 0xF0);
    em8(cs, 0xC6); em8(cs, DP_T0);
    op_lda_imm(cs, '*');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    br_back(cs, 0x80, p2);
    br_end(p3);
    op_rts(cs);

    br_end(p1);
    /* Emit (w - needed) spaces */
    op_sec(cs);
    op_sbc_dp(cs, DP_T2);
    op_sta_dp(cs, DP_T0);
    op_jsr_base(cs, RT_ID_PRINT_SPACES);

    /* Optional '-' */
    op_lda_dp(cs, DP_NEG);
    p1 = br_begin(cs, 0xF0);
    op_lda_imm(cs, '-');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    br_end(p1);

    /* Optional leading '0's (DP_T1) */
    p2 = g_cg.pc;
    op_lda_dp(cs, DP_T1);
    p1 = br_begin(cs, 0xF0);
    em8(cs, 0xC6); em8(cs, DP_T1);
    op_lda_imm(cs, '0');
    { op_jsr(cs, g_cg.rt_unit_putc); };
    br_back(cs, 0x80, p2);
    br_end(p1);

    /* Pop and emit DP_T3 digits */
    p2 = g_cg.pc;
    op_pla(cs);
    { op_jsr(cs, g_cg.rt_unit_putc); };
    em8(cs, 0xC6); em8(cs, DP_T3);
    br_back(cs, 0xD0, p2);
    op_rts(cs);

    /* ---- 19. rt_print_chars_w: Print (SPTR0,SLEN0) in field width DP_T0 (0 -> SLEN0) ---- */
    g_cg.rt_print_chars_w = g_cg.pc;
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xD0);
    op_lda_dp(cs, DP_SLEN0);
    op_sta_dp(cs, DP_T0);
    br_end(p1);
    op_lda_dp(cs, DP_T0);
    op_cmp_dp(cs, DP_SLEN0);
    p1 = br_begin(cs, 0x90);               /* BCC trunc_left */
    op_sec(cs);
    op_sbc_dp(cs, DP_SLEN0);
    op_sta_dp(cs, DP_T0);
    op_jsr_base(cs, RT_ID_PRINT_SPACES);
    op_jmp_base(cs, RT_ID_PRINT_CHARS);
    br_end(p1);
    op_lda_dp(cs, DP_T0);
    op_sta_dp(cs, DP_SLEN0);
    op_jmp_base(cs, RT_ID_PRINT_CHARS);

    /* ---- 20. rt_read_i16_w: Parse DP_T0 chars from buffered record as signed int -> A ---- */
    g_cg.rt_read_i16_w = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_NEG);
    em8(cs, 0x64); em8(cs, DP_T3);
    p_loop = g_cg.pc;
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xF0);               /* BEQ rdi_done */
    em8(cs, 0xC6); em8(cs, DP_T0);
    op_jsr_base(cs, RT_ID_LINE_GETC);
    em8(cs, 0xC9); em16(cs, ' '); br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, '+'); br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, '-');
    p2 = br_begin(cs, 0xD0);
    em8(cs, 0xE6); em8(cs, DP_NEG);
    br_back(cs, 0x80, p_loop);
    br_end(p2);

    op_sec(cs);
    em8(cs, 0xE9); em16(cs, '0');
    p2 = br_begin(cs, 0x90);
    em8(cs, 0xC9); em16(cs, 10);
    p3 = br_begin(cs, 0xB0);
    op_pha(cs);                            /* save digit */
    op_lda_dp(cs, DP_T0);
    op_pha(cs);                            /* save remaining width */
    op_lda_dp(cs, DP_T3);
    op_sta_dp(cs, DP_T1);
    op_lda_imm(cs, 10);
    op_sta_dp(cs, DP_T0);
    op_jsr(cs, g_cg.rt_mul16);
    op_sta_dp(cs, DP_T3);
    op_pla(cs);
    op_sta_dp(cs, DP_T0);
    op_pla(cs);
    op_clc(cs);
    op_adc_dp(cs, DP_T3);
    op_sta_dp(cs, DP_T3);
    br_end(p2);
    br_end(p3);
    br_back(cs, 0x80, p_loop);

    br_end(p1);
    op_lda_dp(cs, DP_T3);
    em8(cs, 0xA6); em8(cs, DP_NEG);
    p1 = br_begin(cs, 0xF0);
    em8(cs, 0x49); em16(cs, 0xFFFF);
    em8(cs, 0x1A);
    br_end(p1);
    op_rts(cs);

    /* ---- 21. rt_read_chars_w: Read Aw (DP_T0) from buffered record into (SPTR0,SLEN0) ---- */
    g_cg.rt_read_chars_w = g_cg.pc;
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xD0);
    op_lda_dp(cs, DP_SLEN0);
    op_sta_dp(cs, DP_T0);
    br_end(p1);

    /* ANSI F77 13.5.11: if w > len, skip leftmost (w - len) input chars */
    p_loop = g_cg.pc;
    op_lda_dp(cs, DP_SLEN0);
    op_cmp_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xB0);               /* BCS skip_done (SLEN0 >= T0) */
    em8(cs, 0xC6); em8(cs, DP_T0);
    op_jsr_base(cs, RT_ID_LINE_GETC);
    br_back(cs, 0x80, p_loop);
    br_end(p1);

    em8(cs, 0x64); em8(cs, DP_T3);
    p2 = g_cg.pc;
    op_lda_dp(cs, DP_T3);
    op_cmp_dp(cs, DP_SLEN0);
    p1 = br_begin(cs, 0xB0);               /* BCS rdc_done */
    op_cmp_dp(cs, DP_T0);
    p3 = br_begin(cs, 0xB0);               /* BCS rdc_pad */
    op_jsr_base(cs, RT_ID_LINE_GETC);
    p4 = br_begin(cs, 0x80);
    br_end(p3);
    op_lda_imm(cs, ' ');
    br_end(p4);
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0x92); em8(cs, DP_SPTR0);
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xE6); em8(cs, DP_SPTR0);
    em8(cs, 0xE6); em8(cs, DP_T3);
    br_back(cs, 0x80, p2);
    br_end(p1);
    op_rts(cs);

    /* ---- 22. rt_print_bool_w: Print logical A in width DP_T0 (Lw) ---- */
    g_cg.rt_print_bool_w = g_cg.pc;
    op_pha(cs);
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xF0);
    em8(cs, 0x3A);                          /* DEC A (w - 1 spaces) */
    op_sta_dp(cs, DP_T0);
    op_jsr_base(cs, RT_ID_PRINT_SPACES);
    br_end(p1);
    op_pla(cs);
    p1 = br_begin(cs, 0xF0);
    op_lda_imm(cs, 'T');
    p2 = br_begin(cs, 0x80);
    br_end(p1);
    op_lda_imm(cs, 'F');
    br_end(p2);
    { op_jsr(cs, g_cg.rt_unit_putc); };
    op_rts(cs);

    /* ---- 23. rt_read_bool_w: Read Lw (DP_T0) from buffered record -> A (0/1) ---- */
    g_cg.rt_read_bool_w = g_cg.pc;
    em8(cs, 0x64); em8(cs, DP_T1);          /* result = 0 (.FALSE.) */
    em8(cs, 0x64); em8(cs, DP_T2);          /* found = 0 */
    p_loop = g_cg.pc;
    op_lda_dp(cs, DP_T0);
    p1 = br_begin(cs, 0xF0);                /* BEQ done */
    em8(cs, 0xC6); em8(cs, DP_T0);
    op_jsr_base(cs, RT_ID_LINE_GETC);
    op_pha(cs);
    op_lda_dp(cs, DP_T2);
    p2 = br_begin(cs, 0xD0);                /* BNE already_found */
    op_pla(cs);
    em8(cs, 0xC9); em16(cs, ' '); br_back(cs, 0xF0, p_loop);
    em8(cs, 0xC9); em16(cs, '.'); br_back(cs, 0xF0, p_loop);
    em8(cs, 0xE6); em8(cs, DP_T2);          /* found = 1 */
    em8(cs, 0xC9); em16(cs, 'T');
    p3 = br_begin(cs, 0xF0);
    em8(cs, 0xC9); em16(cs, 't');
    p4 = br_begin(cs, 0xD0);
    br_end(p3);
    op_lda_imm(cs, 1);
    op_sta_dp(cs, DP_T1);
    br_end(p4);
    br_back(cs, 0x80, p_loop);
    br_end(p2);
    op_pla(cs);
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    op_lda_dp(cs, DP_T1);
    op_rts(cs);

    /* ---- 24. rt_if_clear: Space-fill (DP_IF_PTR)[0..DP_IF_LEN-1] ---- */
    g_cg.rt_if_clear = g_cg.pc;
    em8(cs, 0xA0); em16(cs, 0);             /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0xC4); em8(cs, DP_IF_LEN);
    p1 = br_begin(cs, 0xB0);                /* BCS done */
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xA9); em8(cs, ' ');
    em8(cs, 0x91); em8(cs, DP_IF_PTR);
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xC8);
    br_back(cs, 0x80, p_loop);
    br_end(p1);
    op_rts(cs);

    /* ---- 25. rt_out_buf_begin/flush/end: Record buffer for Tn/TLn/TRn WRITE ---- */
    g_cg.rt_out_buf_begin = g_cg.pc;
    op_lda_dp(cs, DP_IO_MODE);
    op_sta_dp(cs, DP_OUT_SAV);
    em8(cs, 0xC9); em16(cs, 0x0003);
    p1 = br_begin(cs, 0xF0);                /* BEQ already internal file */
    op_lda_imm(cs, CG_EFF_LINE_BUF(cs)); op_sta_dp(cs, DP_IF_PTR);
    op_lda_imm(cs, 250);            op_sta_dp(cs, DP_IF_LEN);
    em8(cs, 0x64); em8(cs, DP_IF_POS);
    em8(cs, 0x64); em8(cs, DP_OUT_MAX);
    op_jsr_base(cs, RT_ID_IF_CLEAR);
    op_lda_imm(cs, 0x0003); op_sta_dp(cs, DP_IO_MODE);
    br_end(p1);
    op_rts(cs);

    g_cg.rt_out_buf_flush = g_cg.pc;
    op_lda_dp(cs, DP_OUT_SAV);
    em8(cs, 0xC9); em16(cs, 0x0003);
    p1 = br_begin(cs, 0xD0);                /* BNE flush_to_ext */
    em8(cs, 0x64); em8(cs, DP_IF_POS);
    op_rts(cs);
    br_end(p1);
    op_sta_dp(cs, DP_IO_MODE);              /* restore external IO_MODE */
    em8(cs, 0xA0); em16(cs, 0);             /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0xC4); em8(cs, DP_OUT_MAX);
    p2 = br_begin(cs, 0xB0);                /* BCS flush_nl */
    em8(cs, 0xB9); em16(cs, CG_EFF_LINE_BUF(cs));
    em8(cs, 0x29); em16(cs, 0x00FF);
    { op_jsr(cs, g_cg.rt_unit_putc); };
    em8(cs, 0xC8);
    br_back(cs, 0x80, p_loop);
    br_end(p2);
    op_jsr(cs, g_cg.rt_print_nl);
    op_lda_imm(cs, CG_EFF_LINE_BUF(cs)); op_sta_dp(cs, DP_IF_PTR);
    op_lda_imm(cs, 250);            op_sta_dp(cs, DP_IF_LEN);
    em8(cs, 0x64); em8(cs, DP_IF_POS);
    em8(cs, 0x64); em8(cs, DP_OUT_MAX);
    op_jsr_base(cs, RT_ID_IF_CLEAR);
    op_lda_imm(cs, 0x0003); op_sta_dp(cs, DP_IO_MODE);
    op_rts(cs);

    g_cg.rt_out_buf_end = g_cg.pc;
    op_lda_dp(cs, DP_OUT_SAV);
    op_sta_dp(cs, DP_IO_MODE);
    op_rts(cs);
}

void cg_init(CompilerState *cs) {
    memset(&g_cg, 0, sizeof(g_cg));
    g_cg.pc       = CG_IS_FUZIX(cs) ? CG_FUZIX_CODE_BASE : 0u;
    g_cg.data_ptr = CG_IS_FUZIX(cs) ? CG_FUZIX_DATA_BASE : CG_DATA_BASE;
    cg_init_prologue(cs);
    cg_init_math(cs);
    cg_init_basic_io(cs);
    /* cg_init_char_ops and cg_init_fmt_io deferred to cg_finalize_and_write() */
    g_cg.num32.code            = g_cg.code;
    g_cg.num32.pc              = &g_cg.pc;
    g_cg.num32.code_max        = CG_CODE_MAX;
    g_cg.num32.rt_unit_putc = g_cg.rt_unit_putc;
    g_cg.num32.rt_unit_getc = g_cg.rt_unit_getc;
    g_cg.num32.str_tmp_addr    = CG_IS_FUZIX(cs) ? CG_FUZIX_STR_TMP : CG_STR_TMP;
    g_cg.num32.rt_print_spaces = 0;
    g_cg.num32.rt_line_getc    = 0;
#ifdef FORT_ON_FUZIX
    g_cg.num32.use_math_rom    = 1u;
#else
    g_cg.num32.use_math_rom    = (uint8_t)(!cs->standalone);
#endif
#ifdef FORT_TARGET_FUZIX
    g_cg.num32.rt_mrom_in      = g_cg.rt_mrom_in;
    g_cg.num32.rt_mrom_out     = g_cg.rt_mrom_out;
#endif
    /* Deferred to cg_finalize_and_write() for dead-runtime stripping */
}

static void emit_expr(CompilerState *cs, int16_t nd_idx);
static void emit_char_expr(CompilerState *cs, int16_t nd_idx);
static int  is_num32_type(FnType t);
static void emit_convert_num(CompilerState *cs, FnType from, FnType to);
static void emit_expr32(CompilerState *cs, int16_t nd_idx, FnType want_ty);

static void record_common_fixup(CompilerState *cs, uint16_t patch_off,
                                uint8_t common_idx, uint16_t byte_off) {
    CommonFixup *cf;
    if (g_cg.common_fixup_count >= CG_MAX_COMMON_FIXUPS) {
        fn_error(cs, DIAG_LIMIT, 0, "Too many COMMON variable references (max %u)",
                 CG_MAX_COMMON_FIXUPS);
        return;
    }
    cf = &g_cg.common_fixups[g_cg.common_fixup_count++];
    cf->patch_off = patch_off;
    cf->common_idx = common_idx;
    cf->byte_off = byte_off;
}

static void emit_sym_base_imm(CompilerState *cs, const Symbol *sym) {
    em8(cs, 0xA9); /* LDA #imm16 */
    if (sym->sclass == SC_COMMON) {
        record_common_fixup(cs, g_cg.pc, (uint8_t)sym->common_idx, sym->addr_or_off);
        em16(cs, 0);
    } else {
        em16(cs, sym->addr_or_off);
    }
}

static void emit_load_sym(CompilerState *cs, int16_t sidx) {
    const Symbol *sym = &cs->syms[sidx];
    if (sym->sclass == SC_DUMMY) {
        op_lda_abs(cs, sym->addr_or_off);
        op_sta_dp(cs, DP_PTR);
        op_lda_ind(cs, DP_PTR);
    } else if (sym->sclass == SC_COMMON) {
        em8(cs, 0xAD); /* LDA abs */
        record_common_fixup(cs, g_cg.pc, (uint8_t)sym->common_idx, sym->addr_or_off);
        em16(cs, 0);
    } else {
        op_lda_abs(cs, sym->addr_or_off);
    }
}

static void emit_store_sym(CompilerState *cs, int16_t sidx) {
    const Symbol *sym = &cs->syms[sidx];
    if (sym->sclass == SC_DUMMY) {
        op_pha(cs);
        op_lda_abs(cs, sym->addr_or_off);
        op_sta_dp(cs, DP_PTR);
        op_pla(cs);
        op_sta_ind(cs, DP_PTR);
    } else if (sym->sclass == SC_COMMON) {
        em8(cs, 0x8D); /* STA abs */
        record_common_fixup(cs, g_cg.pc, (uint8_t)sym->common_idx, sym->addr_or_off);
        em16(cs, 0);
    } else {
        op_sta_abs(cs, sym->addr_or_off);
    }
}

/* Compute 16-bit element address of ND_VAR or ND_ARRAY_REF into A */
static void emit_lvalue_addr(CompilerState *cs, int16_t nd_idx) {
    const AstNode *nd = &cs->nodes[nd_idx];
    const Symbol *sym = &cs->syms[nd->a];

    if (nd->kind == ND_VAR) {
        if (sym->sclass == SC_DUMMY) {
            op_lda_abs(cs, sym->addr_or_off);
        } else {
            emit_sym_base_imm(cs, sym);
        }
        return;
    }

    {
        int16_t subs[FN_MAX_DIMS];
        uint8_t n = 0;
        int16_t cur = nd->b;
        int d;
        while (cur >= 0 && n < FN_MAX_DIMS) {
            subs[n++] = cur;
            cur = cs->nodes[cur].c;
        }

        d = (int)n - 1;
        emit_expr(cs, subs[d]);
        if (sym->dims[d].lo != 0) {
            op_sec(cs);
            em8(cs, 0xE9); em16(cs, (uint16_t)sym->dims[d].lo);
        }
        for (d = (int)n - 2; d >= 0; d--) {
            uint16_t span = (uint16_t)(sym->dims[d].hi - sym->dims[d].lo + 1);
            op_sta_dp(cs, DP_T1);
            op_lda_imm(cs, span);
            op_sta_dp(cs, DP_T0);
            op_jsr(cs, g_cg.rt_mul16);
            op_pha(cs);
            emit_expr(cs, subs[d]);
            if (sym->dims[d].lo != 0) {
                op_sec(cs);
                em8(cs, 0xE9); em16(cs, (uint16_t)sym->dims[d].lo);
            }
            op_sta_dp(cs, DP_T0);
            op_pla(cs);
            op_clc(cs);
            op_adc_dp(cs, DP_T0);
        }

        if (sym->sclass == SC_DUMMY && sym->type == TY_CHAR && sym->char_len == 0) {
            uint16_t len_slot = (uint16_t)(cs->globals[cs->unit_global_idx].char_len_base +
                                           sym->param_slot * 2u);
            op_sta_dp(cs, DP_T1);
            op_lda_abs(cs, len_slot);
            op_sta_dp(cs, DP_T0);
            op_jsr(cs, g_cg.rt_mul16);
            op_sta_dp(cs, DP_T0);
        } else if (sym->elem_size == 2) {
            em8(cs, 0x0A);              /* ASL A (* 2 bytes per element) */
            op_sta_dp(cs, DP_T0);
        } else if (sym->elem_size == 1) {
            op_sta_dp(cs, DP_T0);
        } else {
            op_sta_dp(cs, DP_T1);
            op_lda_imm(cs, sym->elem_size);
            op_sta_dp(cs, DP_T0);
            op_jsr(cs, g_cg.rt_mul16);
            op_sta_dp(cs, DP_T0);
        }
        if (sym->sclass == SC_DUMMY) {
            op_lda_abs(cs, sym->addr_or_off);
        } else {
            emit_sym_base_imm(cs, sym);
        }
        op_clc(cs);
        op_adc_dp(cs, DP_T0);
    }
}

/* Signed 16-bit comparison: T1 <op> T0 -> A = 1 (.TRUE.) or 0 (.FALSE.) */
static void emit_relop(CompilerState *cs, TokenKind op) {
    uint16_t b_true, b_done;
    if (op == TOK_EQ || op == TOK_NE) {
        op_lda_dp(cs, DP_T1);
        op_cmp_dp(cs, DP_T0);
        b_true = br_begin(cs, (op == TOK_EQ) ? 0xF0 : 0xD0);
        op_lda_imm(cs, 0);
        b_done = br_begin(cs, 0x80);
        br_end(b_true);
        op_lda_imm(cs, 1);
        br_end(b_done);
        return;
    }

    if (op == TOK_GT || op == TOK_LE) {
        op_lda_dp(cs, DP_T0);
        op_sec(cs);
        op_sbc_dp(cs, DP_T1);
    } else {
        op_lda_dp(cs, DP_T1);
        op_sec(cs);
        op_sbc_dp(cs, DP_T0);
    }
    {
        uint16_t b_noov = br_begin(cs, 0x50); /* BVC no_ov */
        em8(cs, 0x49); em16(cs, 0x8000);      /* EOR #$8000 */
        br_end(b_noov);
    }
    b_true = br_begin(cs, (op == TOK_LT || op == TOK_GT) ? 0x30 : 0x10);
    op_lda_imm(cs, 0);
    b_done = br_begin(cs, 0x80);
    br_end(b_true);
    op_lda_imm(cs, 1);
    br_end(b_done);
}

static void record_call_fixup(CompilerState *cs, uint16_t patch_off, uint16_t gidx) {
    if (g_cg.call_fixup_count >= CG_MAX_CALL_FIXUPS) {
        fn_error(cs, DIAG_LIMIT, 0, "Too many cross-unit calls (max %u)", CG_MAX_CALL_FIXUPS);
        return;
    }
    g_cg.call_fixups[g_cg.call_fixup_count].patch_off = patch_off;
    g_cg.call_fixups[g_cg.call_fixup_count].glob_idx = gidx;
    g_cg.call_fixup_count++;
}

static void emit_call_args_and_jsr(CompilerState *cs, int16_t gidx, int16_t first_arg) {
    GlobalSym *g = &cs->globals[gidx];
    uint16_t arg_base, len_base;
    uint16_t idx = 0;
    int16_t cur = first_arg;

    if (g->param_base == 0 && g->arity > 0) {
        g->param_base = alloc_data(cs, (uint16_t)(g->arity * 2u));
        g->char_len_base = alloc_data(cs, (uint16_t)(g->arity * 2u));
    }
    arg_base = g->param_base;
    len_base = g->char_len_base;

    while (cur >= 0) {
        const AstNode *arg = &cs->nodes[cur];
        if (arg->type == TY_CHAR) {
            emit_char_expr(cs, cur);
            op_sta_abs(cs, (uint16_t)(arg_base + idx * 2u));
            op_lda_dp(cs, DP_T0);
            op_sta_abs(cs, (uint16_t)(len_base + idx * 2u));
        } else {
            if (arg->kind == ND_VAR || arg->kind == ND_ARRAY_REF) {
                emit_lvalue_addr(cs, cur);
            } else if (is_num32_type(arg->type)) {
                uint16_t tmp = alloc_data(cs, 4);
                emit_expr32(cs, cur, arg->type);
                op_lda_dp(cs, DP_A32_LO);
                op_sta_abs(cs, tmp);
                op_lda_dp(cs, DP_A32_HI);
                op_sta_abs(cs, (uint16_t)(tmp + 2u));
                op_lda_imm(cs, tmp);
            } else {
                uint16_t tmp = alloc_data(cs, 2);
                emit_expr(cs, cur);
                op_sta_abs(cs, tmp);
                op_lda_imm(cs, tmp);
            }
            op_sta_abs(cs, (uint16_t)(arg_base + idx * 2u));
        }
        idx++;
        cur = arg->c;
    }

    em8(cs, 0x20);
    record_call_fixup(cs, g_cg.pc, (uint16_t)gidx);
    em16(cs, 0);
}

static void emit_intrinsic(CompilerState *cs, IntrinsicId id, int16_t first_arg) {
    int16_t a1 = first_arg;
    int16_t a2 = (a1 >= 0) ? cs->nodes[a1].c : -1;
    uint16_t p1, p2;

    switch (id) {
    case INTR_IABS:
    case INTR_ABS:
        emit_expr(cs, a1);
        p1 = br_begin(cs, 0x10);
        em8(cs, 0x49); em16(cs, 0xFFFF);
        em8(cs, 0x1A);
        br_end(p1);
        break;
    case INTR_CHAR:
        break;
    case INTR_INT:
    case INTR_IFIX:
        if (is_num32_type(cs->nodes[a1].type)) {
            emit_expr32(cs, a1, cs->nodes[a1].type);
            emit_convert_num(cs, cs->nodes[a1].type, TY_INT16);
        } else {
            emit_expr(cs, a1);
        }
        break;
    case INTR_LEN:
        emit_char_expr(cs, a1);
        op_lda_dp(cs, DP_T0);
        break;
    case INTR_ICHAR:
        emit_char_expr(cs, a1);
        op_sta_dp(cs, DP_PTR);
        em8(cs, 0xE2); em8(cs, 0x20);
        em8(cs, 0xB2); em8(cs, DP_PTR);
        em8(cs, 0xC2); em8(cs, 0x20);
        em8(cs, 0x29); em16(cs, 0x00FF);
        break;
    case INTR_INDEX: {
        uint16_t b_nonempty, b_outer, b_no_fit, b_inner, b_eq_ch, b_done_all;
        emit_char_expr(cs, a1);
        op_pha(cs);
        op_lda_dp(cs, DP_T0);
        op_pha(cs);
        emit_char_expr(cs, a2);
        op_sta_dp(cs, DP_SPTR0);
        op_lda_dp(cs, DP_T0);
        op_sta_dp(cs, DP_SLEN0);
        op_pla(cs);
        op_sta_dp(cs, DP_SLEN1);
        op_pla(cs);
        op_sta_dp(cs, DP_SPTR1);

        op_lda_dp(cs, DP_SLEN0);
        b_nonempty = br_begin(cs, 0xD0);
        op_lda_imm(cs, 1);
        b_done_all = br_begin(cs, 0x80);
        br_end(b_nonempty);

        em8(cs, 0x64); em8(cs, DP_T2);
        b_outer = g_cg.pc;
        op_lda_dp(cs, DP_T2);
        op_clc(cs);
        op_adc_dp(cs, DP_SLEN0);
        op_cmp_dp(cs, DP_SLEN1);
        p1 = br_begin(cs, 0xF0);        /* BEQ fit_ok */
        b_no_fit = br_begin(cs, 0xB0);  /* BCS not_found */
        br_end(p1);

        em8(cs, 0xA0); em16(cs, 0);
        b_inner = g_cg.pc;
        em8(cs, 0xC4); em8(cs, DP_SLEN0);
        p1 = br_begin(cs, 0xB0);        /* BCS matched */
        em8(cs, 0xE2); em8(cs, 0x20);
        em8(cs, 0xB1); em8(cs, DP_SPTR1);
        em8(cs, 0xD1); em8(cs, DP_SPTR0);
        em8(cs, 0xC2); em8(cs, 0x20);
        b_eq_ch = br_begin(cs, 0xF0);
        em8(cs, 0xE6); em8(cs, DP_SPTR1);
        em8(cs, 0xE6); em8(cs, DP_T2);
        br_back(cs, 0x80, b_outer);
        br_end(b_eq_ch);
        em8(cs, 0xC8);
        br_back(cs, 0x80, b_inner);

        br_end(p1);
        op_lda_dp(cs, DP_T2);
        em8(cs, 0x1A);                  /* INC A (1-based index) */
        p2 = br_begin(cs, 0x80);

        br_end(b_no_fit);
        op_lda_imm(cs, 0);
        br_end(p2);
        br_end(b_done_all);
        break;
    }
    case INTR_NINT: {
        uint16_t br_pos, br_join;
        emit_expr32(cs, a1, TY_REAL32);
        /* ANSI F77: INT(x + 0.5) if x >= 0, INT(x - 0.5) if x < 0 */
        op_lda_imm(cs, 0x0000u);
        op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x29); em16(cs, 0x8000u);
        br_pos = br_begin(cs, 0xF0);        /* BEQ positive/zero */
        op_lda_imm(cs, 0xBF00u);            /* -0.5f */
        br_join = br_begin(cs, 0x80);       /* BRA join */
        br_end(br_pos);
        op_lda_imm(cs, 0x3F00u);            /* +0.5f */
        br_end(br_join);
        op_sta_dp(cs, DP_B32_HI);
        op_jsr_n32(cs, N32_ID_FADD);
        op_jsr_n32(cs, N32_ID_F32_TO_I32);
        op_lda_dp(cs, DP_A32_LO);
        break;
    }
    case INTR_MOD:
        if (is_num32_type(cs->nodes[a1].type)) {
            emit_expr32(cs, a1, cs->nodes[a1].type);
            emit_convert_num(cs, cs->nodes[a1].type, TY_INT16);
        } else {
            emit_expr(cs, a1);
        }
        op_pha(cs);
        if (is_num32_type(cs->nodes[a2].type)) {
            emit_expr32(cs, a2, cs->nodes[a2].type);
            emit_convert_num(cs, cs->nodes[a2].type, TY_INT16);
        } else {
            emit_expr(cs, a2);
        }
        op_sta_dp(cs, DP_T0);
        op_pla(cs);
        op_sta_dp(cs, DP_T1);
        op_jsr(cs, g_cg.rt_divmod16);
        op_lda_dp(cs, DP_T2);
        break;
    case INTR_MIN0:
    case INTR_MAX0:
    case INTR_MIN:
    case INTR_MAX:
        if (is_num32_type(cs->nodes[a1].type)) {
            emit_expr32(cs, a1, cs->nodes[a1].type);
            emit_convert_num(cs, cs->nodes[a1].type, TY_INT16);
        } else {
            emit_expr(cs, a1);
        }
        while (a2 >= 0) {
            op_pha(cs);
            if (is_num32_type(cs->nodes[a2].type)) {
                emit_expr32(cs, a2, cs->nodes[a2].type);
                emit_convert_num(cs, cs->nodes[a2].type, TY_INT16);
            } else {
                emit_expr(cs, a2);
            }
            op_sta_dp(cs, DP_T0);
            op_pla(cs);
            op_sta_dp(cs, DP_T1);
            emit_relop(cs, (id == INTR_MIN0 || id == INTR_MIN) ? TOK_LT : TOK_GT);
            p1 = br_begin(cs, 0xF0);    /* BEQ pick_T0 */
            op_lda_dp(cs, DP_T1);
            p2 = br_begin(cs, 0x80);    /* BRA done */
            br_end(p1);
            op_lda_dp(cs, DP_T0);
            br_end(p2);
            a2 = cs->nodes[a2].c;
        }
        break;
    case INTR_ISIGN:
    case INTR_SIGN:
        if (is_num32_type(cs->nodes[a1].type)) {
            emit_expr32(cs, a1, cs->nodes[a1].type);
            emit_convert_num(cs, cs->nodes[a1].type, TY_INT16);
        } else {
            emit_expr(cs, a1);
        }
        p1 = br_begin(cs, 0x10);
        em8(cs, 0x49); em16(cs, 0xFFFF);
        em8(cs, 0x1A);
        br_end(p1);
        op_pha(cs);
        if (is_num32_type(cs->nodes[a2].type)) {
            emit_expr32(cs, a2, cs->nodes[a2].type);
            emit_convert_num(cs, cs->nodes[a2].type, TY_INT16);
        } else {
            emit_expr(cs, a2);
        }
        p1 = br_begin(cs, 0x10);        /* BPL keep_pos */
        op_pla(cs);
        em8(cs, 0x49); em16(cs, 0xFFFF);
        em8(cs, 0x1A);
        p2 = br_begin(cs, 0x80);
        br_end(p1);
        op_pla(cs);
        br_end(p2);
        break;
    case INTR_IDIM:
    case INTR_DIM:
        if (is_num32_type(cs->nodes[a1].type)) {
            emit_expr32(cs, a1, cs->nodes[a1].type);
            emit_convert_num(cs, cs->nodes[a1].type, TY_INT16);
        } else {
            emit_expr(cs, a1);
        }
        op_pha(cs);
        if (is_num32_type(cs->nodes[a2].type)) {
            emit_expr32(cs, a2, cs->nodes[a2].type);
            emit_convert_num(cs, cs->nodes[a2].type, TY_INT16);
        } else {
            emit_expr(cs, a2);
        }
        op_sta_dp(cs, DP_T0);
        op_pla(cs);
        op_sec(cs);
        op_sbc_dp(cs, DP_T0);
        p1 = br_begin(cs, 0x10);
        op_lda_imm(cs, 0);
        br_end(p1);
        break;
    default:
        break;
    }
}

static uint16_t estimate_char_max_len(const CompilerState *cs, int16_t nd_idx) {
    const AstNode *nd = &cs->nodes[nd_idx];
    if (nd->kind == ND_STR) {
        uint16_t n = (uint16_t)strlen(fn_pool_str(cs, (uint16_t)nd->ival));
        return (n > 0) ? n : 1u;
    }
    if (nd->kind == ND_VAR || nd->kind == ND_ARRAY_REF) {
        const Symbol *sym = &cs->syms[nd->a];
        return (sym->char_len > 0) ? sym->char_len : FN_CHAR_MAX_LEN;
    }
    if (nd->kind == ND_SUBSTR) {
        if (nd->a >= 0 && nd->b >= 0 &&
            cs->nodes[nd->a].kind == ND_INT && cs->nodes[nd->b].kind == ND_INT) {
            int32_t span = cs->nodes[nd->b].ival - cs->nodes[nd->a].ival + 1;
            return (span > 0 && span <= FN_CHAR_MAX_LEN) ? (uint16_t)span : 1u;
        }
        return estimate_char_max_len(cs, nd->op);
    }
    if (nd->kind == ND_BINOP && nd->op == TOK_CONCAT) {
        uint32_t tot = (uint32_t)estimate_char_max_len(cs, nd->a) +
                       (uint32_t)estimate_char_max_len(cs, nd->b);
        return (tot > FN_CHAR_MAX_LEN) ? FN_CHAR_MAX_LEN : (uint16_t)tot;
    }
    if (nd->kind == ND_CALL_EXPR) {
        const Symbol *sym = &cs->syms[nd->a];
        if (sym->sclass == SC_INTRINSIC && (IntrinsicId)sym->addr_or_off == INTR_CHAR) {
            return 1u;
        }
        if (sym->char_len > 0) return sym->char_len;
        {
            int16_t gidx = glob_find(cs, fn_pool_str(cs, sym->name_off));
            if (gidx >= 0 && cs->globals[gidx].ret_char_len > 0) {
                return cs->globals[gidx].ret_char_len;
            }
        }
        return FN_CHAR_MAX_LEN;
    }
    return FN_CHAR_MAX_LEN;
}

static void emit_load_sym_char_len(CompilerState *cs, const Symbol *sym) {
    if (sym->sclass == SC_DUMMY && sym->char_len == 0) {
        uint16_t len_slot = (uint16_t)(cs->globals[cs->unit_global_idx].char_len_base +
                                       sym->param_slot * 2u);
        op_lda_abs(cs, len_slot);
    } else {
        op_lda_imm(cs, (sym->char_len > 0) ? sym->char_len : 1u);
    }
}

/* Evaluate TY_CHAR expression: returns Bank $02 address in A and byte length in DP_T0 */
static void emit_char_expr(CompilerState *cs, int16_t nd_idx) {
    const AstNode *nd = &cs->nodes[nd_idx];

    if (nd->kind == ND_STR) {
        const char *s = fn_pool_str(cs, (uint16_t)nd->ival);
        uint16_t slen = (uint16_t)strlen(s);
        uint16_t str_addr, skip_patch, k;
        em8(cs, 0x4C);
        skip_patch = g_cg.pc;
        em16(cs, 0);
        str_addr = g_cg.pc;
        for (k = 0; k < slen; k++) {
            em8(cs, (uint8_t)s[k]);
        }
        patch16(skip_patch, g_cg.pc);
        op_lda_imm(cs, slen);
        op_sta_dp(cs, DP_T0);
        op_lda_imm(cs, str_addr);
        return;
    }

    if (nd->kind == ND_VAR || nd->kind == ND_ARRAY_REF) {
        const Symbol *sym = &cs->syms[nd->a];
        emit_lvalue_addr(cs, nd_idx);
        op_pha(cs);
        emit_load_sym_char_len(cs, sym);
        op_sta_dp(cs, DP_T0);
        op_pla(cs);
        return;
    }

    if (nd->kind == ND_SUBSTR) {
        uint16_t p_nonneg;
        emit_char_expr(cs, nd->op);
        op_pha(cs);                  /* push base_addr */
        op_lda_dp(cs, DP_T0);
        op_pha(cs);                  /* push base_len  */

        if (nd->a >= 0) {
            emit_expr(cs, nd->a);
        } else {
            op_lda_imm(cs, 1);
        }
        op_pha(cs);                  /* push lo */

        if (nd->b >= 0) {
            emit_expr(cs, nd->b);
            op_sta_dp(cs, DP_T2);    /* T2 = hi */
            op_pla(cs);
            op_sta_dp(cs, DP_T1);    /* T1 = lo */
            op_pla(cs);              /* discard base_len */
        } else {
            op_pla(cs);
            op_sta_dp(cs, DP_T1);    /* T1 = lo */
            op_pla(cs);
            op_sta_dp(cs, DP_T2);    /* T2 = base_len (default hi) */
        }
        op_pla(cs);                  /* A = base_addr */
        op_clc(cs);
        op_adc_dp(cs, DP_T1);
        op_sec(cs);
        em8(cs, 0xE9); em16(cs, 1);  /* addr = base_addr + lo - 1 */
        op_pha(cs);

        op_lda_dp(cs, DP_T2);
        op_sec(cs);
        op_sbc_dp(cs, DP_T1);
        op_clc(cs);
        em8(cs, 0x69); em16(cs, 1);  /* len = hi - lo + 1 */
        p_nonneg = br_begin(cs, 0x10);
        op_lda_imm(cs, 0);
        br_end(p_nonneg);
        op_sta_dp(cs, DP_T0);
        op_pla(cs);
        return;
    }

    if (nd->kind == ND_BINOP && nd->op == TOK_CONCAT) {
        uint16_t cap = estimate_char_max_len(cs, nd_idx);
        uint16_t dst_buf = alloc_data(cs, (uint16_t)((cap + 1u) & ~1u));
        uint16_t p_clamp;

        /* Evaluate LHS and copy immediately into dst_buf (safe even for F('A') // F('B')) */
        emit_char_expr(cs, nd->a);
        op_sta_dp(cs, DP_SPTR1);
        op_lda_dp(cs, DP_T0);
        op_sta_dp(cs, DP_SLEN1);
        op_sta_dp(cs, DP_SLEN0);
        op_pha(cs);                  /* save lhs_len on stack */
        op_lda_imm(cs, dst_buf);
        op_sta_dp(cs, DP_SPTR0);
        op_jsr_base(cs, RT_ID_STR_COPY);

        /* Evaluate RHS */
        emit_char_expr(cs, nd->b);
        op_sta_dp(cs, DP_SPTR1);
        op_lda_dp(cs, DP_T0);
        op_sta_dp(cs, DP_SLEN1);

        op_pla(cs);                  /* A = lhs_len */
        op_sta_dp(cs, DP_T2);
        op_lda_imm(cs, dst_buf);
        op_clc(cs);
        op_adc_dp(cs, DP_T2);
        op_sta_dp(cs, DP_SPTR0);
        op_lda_dp(cs, DP_SLEN1);
        op_sta_dp(cs, DP_SLEN0);
        op_jsr_base(cs, RT_ID_STR_COPY);

        op_lda_dp(cs, DP_T2);
        op_clc(cs);
        op_adc_dp(cs, DP_SLEN1);
        em8(cs, 0xC9); em16(cs, cap);
        p_clamp = br_begin(cs, 0x90);
        op_lda_imm(cs, cap);
        br_end(p_clamp);
        op_sta_dp(cs, DP_T0);
        op_lda_imm(cs, dst_buf);
        return;
    }

    if (nd->kind == ND_CALL_EXPR) {
        const Symbol *sym = &cs->syms[nd->a];
        if (sym->sclass == SC_INTRINSIC && (IntrinsicId)sym->addr_or_off == INTR_CHAR) {
            uint16_t cbuf = alloc_data(cs, 2);
            emit_expr(cs, nd->b);
            em8(cs, 0xE2); em8(cs, 0x20);
            em8(cs, 0x8D); em16(cs, cbuf);
            em8(cs, 0xC2); em8(cs, 0x20);
            op_lda_imm(cs, 1);
            op_sta_dp(cs, DP_T0);
            op_lda_imm(cs, cbuf);
            return;
        }
        {
            int16_t gidx = glob_find(cs, fn_pool_str(cs, sym->name_off));
            uint16_t rlen = (sym->char_len > 0) ? sym->char_len : 1u;
            if (gidx >= 0) {
                if (cs->globals[gidx].ret_char_len > 0) {
                    rlen = cs->globals[gidx].ret_char_len;
                }
                emit_call_args_and_jsr(cs, gidx, nd->b);
            }
            op_pha(cs);
            op_lda_imm(cs, rlen);
            op_sta_dp(cs, DP_T0);
            op_pla(cs);
            return;
        }
    }
}

static int is_num32_type(FnType t) {
    return t == TY_INT32 || t == TY_REAL32;
}

static void emit_load_32_from_ptr(CompilerState *cs) {
    op_lda_ind(cs, DP_PTR);
    op_sta_dp(cs, DP_A32_LO);
    em8(cs, 0xA0); em16(cs, 2);             /* LDY #2 */
    em8(cs, 0xB1); em8(cs, DP_PTR);         /* LDA (DP_PTR),Y */
    op_sta_dp(cs, DP_A32_HI);
}

static void emit_store_32_to_ptr(CompilerState *cs) {
    op_lda_dp(cs, DP_A32_LO);
    op_sta_ind(cs, DP_PTR);
    em8(cs, 0xA0); em16(cs, 2);
    op_lda_dp(cs, DP_A32_HI);
    em8(cs, 0x91); em8(cs, DP_PTR);         /* STA (DP_PTR),Y */
}

static void emit_load_sym32(CompilerState *cs, int16_t sidx) {
    const Symbol *sym = &cs->syms[sidx];
    if (sym->sclass == SC_DUMMY) {
        op_lda_abs(cs, sym->addr_or_off);
        op_sta_dp(cs, DP_PTR);
        emit_load_32_from_ptr(cs);
    } else if (sym->sclass == SC_COMMON) {
        emit_sym_base_imm(cs, sym);
        op_sta_dp(cs, DP_PTR);
        emit_load_32_from_ptr(cs);
    } else {
        op_lda_abs(cs, sym->addr_or_off);
        op_sta_dp(cs, DP_A32_LO);
        op_lda_abs(cs, (uint16_t)(sym->addr_or_off + 2u));
        op_sta_dp(cs, DP_A32_HI);
    }
}

static void emit_store_sym32(CompilerState *cs, int16_t sidx) {
    const Symbol *sym = &cs->syms[sidx];
    if (sym->sclass == SC_DUMMY) {
        op_lda_abs(cs, sym->addr_or_off);
        op_sta_dp(cs, DP_PTR);
        emit_store_32_to_ptr(cs);
    } else if (sym->sclass == SC_COMMON) {
        emit_sym_base_imm(cs, sym);
        op_sta_dp(cs, DP_PTR);
        emit_store_32_to_ptr(cs);
    } else {
        op_lda_dp(cs, DP_A32_LO);
        op_sta_abs(cs, sym->addr_or_off);
        op_lda_dp(cs, DP_A32_HI);
        op_sta_abs(cs, (uint16_t)(sym->addr_or_off + 2u));
    }
}

static void emit_store_lvalue32(CompilerState *cs, int16_t lv_idx) {
    const AstNode *lv = &cs->nodes[lv_idx];
    if (lv->kind == ND_VAR) {
        emit_store_sym32(cs, lv->a);
    } else {
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        emit_lvalue_addr(cs, lv_idx);
        op_sta_dp(cs, DP_PTR);
        op_pla(cs); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_LO);
        emit_store_32_to_ptr(cs);
    }
}

static void emit_sext16_to_a32(CompilerState *cs) {
    uint16_t b_pos, b_done;
    op_sta_dp(cs, DP_A32_LO);
    b_pos = br_begin(cs, 0x10);             /* BPL pos */
    op_lda_imm(cs, 0xFFFF);
    b_done = br_begin(cs, 0x80);
    br_end(b_pos);
    op_lda_imm(cs, 0x0000);
    br_end(b_done);
    op_sta_dp(cs, DP_A32_HI);
}

static void emit_convert_num(CompilerState *cs, FnType from, FnType to) {
    if (from == to) return;
    if (from == TY_INT16) {
        emit_sext16_to_a32(cs);
        if (to == TY_REAL32) op_jsr_n32(cs, N32_ID_I32_TO_F32);
    } else if (from == TY_INT32) {
        if (to == TY_INT16) op_lda_dp(cs, DP_A32_LO);
        else if (to == TY_REAL32) op_jsr_n32(cs, N32_ID_I32_TO_F32);
    } else if (from == TY_REAL32) {
        op_jsr_n32(cs, N32_ID_F32_TO_I32);
        if (to == TY_INT16) op_lda_dp(cs, DP_A32_LO);
    }
}

static void emit_intrinsic32(CompilerState *cs, IntrinsicId id, int16_t first_arg) {
    switch (id) {
    case INTR_REAL:
    case INTR_FLOAT:
        emit_expr32(cs, first_arg, TY_REAL32);
        return;
    case INTR_ABS:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x29); em16(cs, 0x7FFF);
        op_sta_dp(cs, DP_A32_HI);
        return;
    case INTR_SQRT:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FSQRT);
        return;
    case INTR_SIN:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FSIN);
        return;
    case INTR_COS:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FCOS);
        return;
    case INTR_TAN:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FTAN);
        return;
    case INTR_EXP:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FEXP);
        return;
    case INTR_LOG:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FLOG);
        return;
    case INTR_LOG10:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FLOG10);
        return;
    case INTR_ATAN:
        emit_expr32(cs, first_arg, TY_REAL32);
        op_jsr_n32(cs, N32_ID_FATAN);
        return;
    case INTR_ATAN2: {
        int16_t arg2 = cs->nodes[first_arg].c;
        emit_expr32(cs, first_arg, TY_REAL32);
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        emit_expr32(cs, arg2, TY_REAL32);
        op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_LO);
        op_jsr_n32(cs, N32_ID_FATAN2);
        return;
    }
    case INTR_SIGN: {
        int16_t arg2 = cs->nodes[first_arg].c;
        uint16_t br_zero, br_non_neg;
        /* ANSI F77: SIGN(a, b) = |a| if b >= 0 (including -0.0), -|a| if b < 0 */
        emit_expr32(cs, first_arg, TY_REAL32);
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x29); em16(cs, 0x7FFFu);
        op_sta_dp(cs, DP_A32_HI);
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        emit_expr32(cs, arg2, TY_REAL32);
        op_lda_imm(cs, 0x0000u);
        op_sta_dp(cs, DP_T0);
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x29); em16(cs, 0x7FFFu);
        em8(cs, 0x05); em8(cs, DP_A32_LO);
        br_zero = br_begin(cs, 0xF0);       /* BEQ b == +/-0.0 -> keep positive */
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x29); em16(cs, 0x8000u);
        op_sta_dp(cs, DP_T0);
        br_end(br_zero);
        op_pla(cs); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_LO);
        op_lda_dp(cs, DP_T0);
        br_non_neg = br_begin(cs, 0xF0);
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x09); em16(cs, 0x8000u);
        op_sta_dp(cs, DP_A32_HI);
        br_end(br_non_neg);
        return;
    }
    case INTR_DIM: {
        int16_t arg2 = cs->nodes[first_arg].c;
        uint16_t br_pos;
        /* ANSI F77: DIM(a, b) = MAX(a - b, 0.0) */
        emit_expr32(cs, first_arg, TY_REAL32);
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        emit_expr32(cs, arg2, TY_REAL32);
        op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_LO);
        op_jsr_n32(cs, N32_ID_FSUB);
        op_lda_dp(cs, DP_A32_HI);
        em8(cs, 0x29); em16(cs, 0x8000u);
        br_pos = br_begin(cs, 0xF0);
        op_lda_imm(cs, 0x0000u);
        op_sta_dp(cs, DP_A32_LO);
        op_sta_dp(cs, DP_A32_HI);
        br_end(br_pos);
        return;
    }
    case INTR_MIN:
    case INTR_MAX:
    case INTR_AMIN1:
    case INTR_AMAX1: {
        int is_min = (id == INTR_MIN || id == INTR_AMIN1);
        int16_t rest = cs->nodes[first_arg].c;
        emit_expr32(cs, first_arg, TY_REAL32);
        while (rest >= 0) {
            uint16_t br_eq, br_keep;
            /* Preserve current best on stack while evaluating candidate */
            op_lda_dp(cs, DP_A32_LO); op_pha(cs);
            op_lda_dp(cs, DP_A32_HI); op_pha(cs);
            emit_expr32(cs, rest, TY_REAL32);
            op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
            op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_LO);
            /* Preserve both cand (B32) and best (A32) across rt_fsub */
            op_lda_dp(cs, DP_B32_LO); op_pha(cs);
            op_lda_dp(cs, DP_B32_HI); op_pha(cs);
            op_lda_dp(cs, DP_A32_LO); op_pha(cs);
            op_lda_dp(cs, DP_A32_HI); op_pha(cs);
            op_jsr_n32(cs, N32_ID_FSUB);     /* A32 = best - cand */
            /* DP_T0 = non-zero iff best < cand (negative and non-zero) */
            op_lda_imm(cs, 0x0000u);
            op_sta_dp(cs, DP_T0);
            op_lda_dp(cs, DP_A32_HI);
            em8(cs, 0x29); em16(cs, 0x7FFFu);
            em8(cs, 0x05); em8(cs, DP_A32_LO);
            br_eq = br_begin(cs, 0xF0);         /* BEQ equal -> DP_T0 stays 0 */
            op_lda_dp(cs, DP_A32_HI);
            em8(cs, 0x29); em16(cs, 0x8000u);
            op_sta_dp(cs, DP_T0);
            br_end(br_eq);
            /* Restore best -> A32, cand -> B32 */
            op_pla(cs); op_sta_dp(cs, DP_A32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_LO);
            op_pla(cs); op_sta_dp(cs, DP_B32_HI);
            op_pla(cs); op_sta_dp(cs, DP_B32_LO);
            /* MIN: keep best if best < cand (BNE); MAX: keep best if best >= cand (BEQ) */
            op_lda_dp(cs, DP_T0);
            br_keep = br_begin(cs, is_min ? 0xD0 : 0xF0);
            op_lda_dp(cs, DP_B32_LO); op_sta_dp(cs, DP_A32_LO);
            op_lda_dp(cs, DP_B32_HI); op_sta_dp(cs, DP_A32_HI);
            br_end(br_keep);
            rest = cs->nodes[rest].c;
        }
        return;
    }

    case INTR_AMOD: {
        int16_t arg2 = cs->nodes[first_arg].c;
        /* AMOD(a, p) = a - REAL(INT(a / p)) * p */
        emit_expr32(cs, first_arg, TY_REAL32);
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        emit_expr32(cs, arg2, TY_REAL32);
        op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI); op_pha(cs);
        op_pla(cs); op_sta_dp(cs, DP_C32_HI); op_sta_dp(cs, DP_B32_HI);
        op_pla(cs); op_sta_dp(cs, DP_C32_LO); op_sta_dp(cs, DP_B32_LO);
        op_pla(cs); op_sta_dp(cs, DP_D32_HI); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_D32_LO); op_sta_dp(cs, DP_A32_LO);
        op_jsr_n32(cs, N32_ID_FDIV);
        op_jsr_n32(cs, N32_ID_F32_TO_I32);
        op_jsr_n32(cs, N32_ID_I32_TO_F32);
        op_lda_dp(cs, DP_C32_LO); op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_C32_HI); op_sta_dp(cs, DP_B32_HI);
        op_jsr_n32(cs, N32_ID_FMUL);
        op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
        op_lda_dp(cs, DP_D32_LO); op_sta_dp(cs, DP_A32_LO);
        op_lda_dp(cs, DP_D32_HI); op_sta_dp(cs, DP_A32_HI);
        op_jsr_n32(cs, N32_ID_FSUB);
        return;
    }
    default:
        break;
    }
}

static void emit_binop32_real(CompilerState *cs, uint16_t op) {
    if (op == TOK_PLUS) {
        op_jsr_n32(cs, N32_ID_FADD);
    } else if (op == TOK_MINUS) {
        op_jsr_n32(cs, N32_ID_FSUB);
    } else if (op == TOK_STAR) {
        op_jsr_n32(cs, N32_ID_FMUL);
    } else if (op == TOK_SLASH) {
        op_jsr_n32(cs, N32_ID_FDIV);
    } else if (op == TOK_POW) {
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        op_lda_dp(cs, DP_B32_LO); op_sta_dp(cs, DP_A32_LO);
        op_lda_dp(cs, DP_B32_HI); op_sta_dp(cs, DP_A32_HI);
        op_jsr_n32(cs, N32_ID_F32_TO_I32);
        op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_LO);
        op_jsr_n32(cs, N32_ID_FPOW_I);
    }
}

static void emit_binop32_int(CompilerState *cs, uint16_t op) {
    if (op == TOK_PLUS) {
        op_clc(cs);
        op_lda_dp(cs, DP_A32_LO); op_adc_dp(cs, DP_B32_LO); op_sta_dp(cs, DP_A32_LO);
        op_lda_dp(cs, DP_A32_HI); op_adc_dp(cs, DP_B32_HI); op_sta_dp(cs, DP_A32_HI);
    } else if (op == TOK_MINUS) {
        op_sec(cs);
        op_lda_dp(cs, DP_A32_LO); op_sbc_dp(cs, DP_B32_LO); op_sta_dp(cs, DP_A32_LO);
        op_lda_dp(cs, DP_A32_HI); op_sbc_dp(cs, DP_B32_HI); op_sta_dp(cs, DP_A32_HI);
    } else if (op == TOK_STAR) {
        op_jsr_n32(cs, N32_ID_MUL32);
    } else if (op == TOK_SLASH) {
        op_jsr_n32(cs, N32_ID_DIVMOD32);
    } else if (op == TOK_POW) {
        op_jsr_n32(cs, N32_ID_POW32);
    }
}

static void emit_expr32(CompilerState *cs, int16_t nd_idx, FnType want_ty) {
    const AstNode *nd = &cs->nodes[nd_idx];
    FnType cur_ty = nd->type;

    if (cur_ty == TY_INT16) {
        emit_expr(cs, nd_idx);
        emit_convert_num(cs, TY_INT16, want_ty);
        return;
    }

    switch (nd->kind) {
    case ND_INT:
    case ND_REAL: {
        uint32_t v = (uint32_t)nd->ival;
        op_lda_imm(cs, (uint16_t)(v & 0xFFFFu));
        op_sta_dp(cs, DP_A32_LO);
        op_lda_imm(cs, (uint16_t)(v >> 16));
        op_sta_dp(cs, DP_A32_HI);
        break;
    }
    case ND_VAR:
        emit_load_sym32(cs, nd->a);
        break;
    case ND_ARRAY_REF:
        emit_lvalue_addr(cs, nd_idx);
        op_sta_dp(cs, DP_PTR);
        emit_load_32_from_ptr(cs);
        break;
    case ND_UNOP:
        emit_expr32(cs, nd->a, cur_ty);
        if (nd->op == TOK_MINUS) {
            if (cur_ty == TY_REAL32) {
                op_lda_dp(cs, DP_A32_HI);
                em8(cs, 0x49); em16(cs, 0x8000);
                op_sta_dp(cs, DP_A32_HI);
            } else {
                op_jsr_n32(cs, N32_ID_NEG32_A);
            }
        }
        break;
    case ND_BINOP:
        if (cur_ty == TY_REAL32 && nd->op == TOK_POW &&
            (cs->nodes[nd->b].type == TY_INT16 || cs->nodes[nd->b].type == TY_INT32)) {
            emit_expr32(cs, nd->a, TY_REAL32);
            op_lda_dp(cs, DP_A32_LO); op_pha(cs);
            op_lda_dp(cs, DP_A32_HI); op_pha(cs);
            emit_expr32(cs, nd->b, TY_INT32);
            op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
            op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_LO);
            op_jsr_n32(cs, N32_ID_FPOW_I);
            break;
        }
        emit_expr32(cs, nd->a, cur_ty);
        op_lda_dp(cs, DP_A32_LO); op_pha(cs);
        op_lda_dp(cs, DP_A32_HI); op_pha(cs);
        emit_expr32(cs, nd->b, cur_ty);
        op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
        op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_HI);
        op_pla(cs); op_sta_dp(cs, DP_A32_LO);
        if (cur_ty == TY_REAL32) emit_binop32_real(cs, nd->op);
        else emit_binop32_int(cs, nd->op);
        break;
    case ND_CALL_EXPR: {
        const Symbol *sym = &cs->syms[nd->a];
        if (sym->sclass == SC_INTRINSIC) {
            if (is_num32_type(cur_ty)) {
                emit_intrinsic32(cs, (IntrinsicId)sym->addr_or_off, nd->b);
            } else {
                emit_intrinsic(cs, (IntrinsicId)sym->addr_or_off, nd->b);
            }
        } else {
            int16_t gidx = glob_find(cs, fn_pool_str(cs, sym->name_off));
            if (gidx >= 0) {
                emit_call_args_and_jsr(cs, gidx, nd->b);
            }
        }
        break;
    }
    default:
        break;
    }

    emit_convert_num(cs, cur_ty, want_ty);
}

static void emit_expr(CompilerState *cs, int16_t nd_idx) {
    const AstNode *nd = &cs->nodes[nd_idx];

    switch (nd->kind) {
    case ND_INT:
    case ND_BOOL:
        op_lda_imm(cs, (uint16_t)nd->ival);
        return;

    case ND_VAR:
        emit_load_sym(cs, nd->a);
        return;

    case ND_ARRAY_REF:
        emit_lvalue_addr(cs, nd_idx);
        op_sta_dp(cs, DP_PTR);
        op_lda_ind(cs, DP_PTR);
        return;

    case ND_UNOP:
        emit_expr(cs, nd->a);
        if (nd->op == TOK_MINUS) {
            em8(cs, 0x49); em16(cs, 0xFFFF);
            em8(cs, 0x1A);
        } else if (nd->op == TOK_NOT) {
            em8(cs, 0x49); em16(cs, 0x0001);
        }
        return;

    case ND_BINOP:
        if (is_num32_type(cs->nodes[nd->a].type) || is_num32_type(cs->nodes[nd->b].type)) {
            FnType cmp_ty = (cs->nodes[nd->a].type == TY_REAL32 || cs->nodes[nd->b].type == TY_REAL32)
                            ? TY_REAL32 : TY_INT32;
            emit_expr32(cs, nd->a, cmp_ty);
            op_lda_dp(cs, DP_A32_LO); op_pha(cs);
            op_lda_dp(cs, DP_A32_HI); op_pha(cs);
            emit_expr32(cs, nd->b, cmp_ty);
            op_lda_dp(cs, DP_A32_LO); op_sta_dp(cs, DP_B32_LO);
            op_lda_dp(cs, DP_A32_HI); op_sta_dp(cs, DP_B32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_HI);
            op_pla(cs); op_sta_dp(cs, DP_A32_LO);
            op_jsr_n32(cs, (uint8_t)((cmp_ty == TY_REAL32) ? N32_ID_FCMP : N32_ID_CMP32));
            op_sta_dp(cs, DP_T1);
            op_lda_imm(cs, 0);
            op_sta_dp(cs, DP_T0);
            emit_relop(cs, (TokenKind)nd->op);
            return;
        }
        if (cs->nodes[nd->a].type == TY_CHAR) {
            emit_char_expr(cs, nd->a);
            op_pha(cs);
            op_lda_dp(cs, DP_T0);
            op_pha(cs);
            emit_char_expr(cs, nd->b);
            op_sta_dp(cs, DP_SPTR0);
            op_lda_dp(cs, DP_T0);
            op_sta_dp(cs, DP_SLEN0);
            op_pla(cs);
            op_sta_dp(cs, DP_SLEN1);
            op_pla(cs);
            op_sta_dp(cs, DP_SPTR1);
            op_jsr_base(cs, RT_ID_STR_CMP);
            op_sta_dp(cs, DP_T1);
            op_lda_imm(cs, 0);
            op_sta_dp(cs, DP_T0);
            emit_relop(cs, (TokenKind)nd->op);
            return;
        }
        emit_expr(cs, nd->a);
        op_pha(cs);
        emit_expr(cs, nd->b);
        op_sta_dp(cs, DP_T0);
        op_pla(cs);
        op_sta_dp(cs, DP_T1);
        switch (nd->op) {
        case TOK_PLUS:  op_clc(cs); op_adc_dp(cs, DP_T0); break;
        case TOK_MINUS: op_sec(cs); op_sbc_dp(cs, DP_T0); break;
        case TOK_STAR:  op_jsr(cs, g_cg.rt_mul16); break;
        case TOK_SLASH: op_jsr(cs, g_cg.rt_divmod16); break;
        case TOK_POW:   op_jsr(cs, g_cg.rt_pow16); break;
        case TOK_AND:   em8(cs, 0x25); em8(cs, DP_T0); break;
        case TOK_OR:    em8(cs, 0x05); em8(cs, DP_T0); break;
        case TOK_EQV:   em8(cs, 0x45); em8(cs, DP_T0); em8(cs, 0x49); em16(cs, 0x0001); break;
        case TOK_NEQV:  em8(cs, 0x45); em8(cs, DP_T0); break;
        default:        emit_relop(cs, (TokenKind)nd->op); break;
        }
        return;

    case ND_CALL_EXPR: {
        const Symbol *sym = &cs->syms[nd->a];
        if (sym->sclass == SC_INTRINSIC) {
            emit_intrinsic(cs, (IntrinsicId)sym->addr_or_off, nd->b);
        } else {
            int16_t gidx = glob_find(cs, fn_pool_str(cs, sym->name_off));
            if (gidx >= 0) {
                emit_call_args_and_jsr(cs, gidx, nd->b);
            }
        }
        return;
    }

    default:
        break;
    }
}

static void emit_store_lvalue(CompilerState *cs, int16_t lv_idx) {
    const AstNode *lv = &cs->nodes[lv_idx];
    if (lv->kind == ND_VAR) {
        emit_store_sym(cs, lv->a);
    } else {
        op_pha(cs);
        emit_lvalue_addr(cs, lv_idx);
        op_sta_dp(cs, DP_PTR);
        op_pla(cs);
        op_sta_ind(cs, DP_PTR);
    }
}

static void emit_formatted_write(CompilerState *cs, int16_t fmt_idx, int16_t first_item, uint16_t line) {
    const FormatEntry *fe = &cs->formats[fmt_idx];
    const uint8_t *bc = &cs->fmt_bc[fe->bc_off];
    uint16_t len = fe->bc_len;
    uint16_t pos = 0;
    int16_t item = first_item;
    int has_tab = 0;

    /* Scan bytecode for tabbing descriptors (Tn / TLn / TRn) */
    {
        uint16_t sp = 0;
        while (sp < len) {
            uint8_t op = bc[sp++];
            if (op == FMT_OP_END) break;
            if (op == FMT_OP_T || op == FMT_OP_TL || op == FMT_OP_TR) {
                has_tab = 1;
                sp++;
            } else if (op == FMT_OP_X || op == FMT_OP_A || op == FMT_OP_L) {
                sp++;
            } else if (op == FMT_OP_I || op == FMT_OP_F || op == FMT_OP_E) {
                sp = (uint16_t)(sp + 2u);
            } else if (op == FMT_OP_GRP_START) {
                sp = (uint16_t)(sp + 3u);
            } else if (op == FMT_OP_LIT) {
                uint8_t sl = bc[sp++];
                sp = (uint16_t)(sp + sl);
            }
        }
    }
    if (has_tab) {
        op_jsr_base(cs, RT_ID_OUT_BUF_BEGIN);
    }

    while (1) {
        uint16_t grp_rem[4] = {0};
        uint16_t grp_pos[4] = {0};
        int gsp = 0;
        int consumed_item = 0;

        while (pos < len) {
            uint8_t op = bc[pos++];
            if (op == FMT_OP_END) {
                break;
            } else if (op == FMT_OP_SLASH) {
                { if (has_tab) op_jsr_base(cs, RT_ID_OUT_BUF_FLUSH); else op_jsr(cs, g_cg.rt_print_nl); }
            } else if (op == FMT_OP_T) {
                uint8_t n = bc[pos++];
                uint16_t b_ok;
                op_lda_imm(cs, (uint16_t)(n > 0 ? (n - 1u) : 0u));
                op_cmp_dp(cs, DP_IF_LEN);
                b_ok = br_begin(cs, 0x90);
                op_lda_dp(cs, DP_IF_LEN);
                br_end(b_ok);
                op_sta_dp(cs, DP_IF_POS);
            } else if (op == FMT_OP_TR) {
                uint8_t n = bc[pos++];
                uint16_t b_ok;
                op_lda_dp(cs, DP_IF_POS);
                op_clc(cs);
                em8(cs, 0x69); em16(cs, n);
                op_cmp_dp(cs, DP_IF_LEN);
                b_ok = br_begin(cs, 0x90);
                op_lda_dp(cs, DP_IF_LEN);
                br_end(b_ok);
                op_sta_dp(cs, DP_IF_POS);
            } else if (op == FMT_OP_TL) {
                uint8_t n = bc[pos++];
                uint16_t b_ok;
                op_lda_dp(cs, DP_IF_POS);
                op_sec(cs);
                em8(cs, 0xE9); em16(cs, n);
                b_ok = br_begin(cs, 0xB0);
                op_lda_imm(cs, 0);
                br_end(b_ok);
                op_sta_dp(cs, DP_IF_POS);
            } else if (op == FMT_OP_X) {
                uint8_t n = bc[pos++];
                op_lda_imm(cs, n);
                op_sta_dp(cs, DP_T0);
                op_jsr_base(cs, RT_ID_PRINT_SPACES);
            } else if (op == FMT_OP_LIT) {
                uint8_t slen = bc[pos++];
                uint16_t str_addr, skip_patch, k;
                em8(cs, 0x4C);
                skip_patch = g_cg.pc;
                em16(cs, 0);
                str_addr = g_cg.pc;
                for (k = 0; k < slen; k++) {
                    em8(cs, bc[pos++]);
                }
                em8(cs, 0);
                patch16(skip_patch, g_cg.pc);
                op_lda_imm(cs, str_addr);
                op_jsr(cs, g_cg.rt_print_str);
            } else if (op == FMT_OP_GRP_START) {
                uint8_t rep = bc[pos++];
                uint16_t skip = (uint16_t)bc[pos] | ((uint16_t)bc[pos + 1] << 8);
                pos = (uint16_t)(pos + 2u);
                if (rep == 0) {
                    pos = (uint16_t)(pos + skip);
                } else {
                    grp_rem[gsp] = rep;
                    grp_pos[gsp] = pos;
                    gsp++;
                }
            } else if (op == FMT_OP_GRP_END) {
                if (gsp > 0) {
                    if (grp_rem[gsp - 1] > 1) {
                        grp_rem[gsp - 1]--;
                        pos = grp_pos[gsp - 1];
                    } else {
                        gsp--;
                    }
                }
            } else if (op == FMT_OP_I) {
                uint8_t w = bc[pos++];
                uint8_t m = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type == TY_INT32) {
                    emit_expr32(cs, item, TY_INT32);
                    op_lda_imm(cs, w);
                    op_sta_dp(cs, DP_FWID);
                    op_jsr_n32(cs, N32_ID_PRINT_I32_W);
                } else if (cs->nodes[item].type == TY_INT16) {
                    emit_expr(cs, item);
                    op_pha(cs);
                    op_lda_imm(cs, w);
                    op_sta_dp(cs, DP_T0);
                    op_lda_imm(cs, m);
                    op_sta_dp(cs, DP_FMODE);
                    op_pla(cs);
                    op_jsr_base(cs, RT_ID_PRINT_I16_W);
                } else {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'I' edit descriptor requires INTEGER item");
                    return;
                }
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_F) {
                uint8_t w = bc[pos++];
                uint8_t d = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_REAL32 &&
                    cs->nodes[item].type != TY_INT16 &&
                    cs->nodes[item].type != TY_INT32) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'F' edit descriptor requires numeric item");
                    return;
                }
                emit_expr32(cs, item, TY_REAL32);
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_FWID);
                op_lda_imm(cs, d);
                op_sta_dp(cs, DP_FDEC);
                op_jsr_n32(cs, N32_ID_PRINT_F32_W);
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_E) {
                uint8_t w = bc[pos++];
                uint8_t d = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_REAL32 &&
                    cs->nodes[item].type != TY_INT16 &&
                    cs->nodes[item].type != TY_INT32) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'E' edit descriptor requires numeric item");
                    return;
                }
                emit_expr32(cs, item, TY_REAL32);
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_FWID);
                op_lda_imm(cs, d);
                op_sta_dp(cs, DP_FDEC);
                op_jsr_n32(cs, N32_ID_PRINT_E32_W);
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_L) {
                uint8_t w = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_LOGICAL16) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'L' edit descriptor requires LOGICAL item");
                    return;
                }
                emit_expr(cs, item);
                op_pha(cs);
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_T0);
                op_pla(cs);
                op_jsr_base(cs, RT_ID_PRINT_BOOL_W);
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_A) {
                uint8_t w = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_CHAR) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'A' edit descriptor requires CHARACTER item");
                    return;
                }
                emit_char_expr(cs, item);
                op_sta_dp(cs, DP_SPTR0);
                op_lda_dp(cs, DP_T0);
                op_sta_dp(cs, DP_SLEN0);
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_T0);
                op_jsr_base(cs, RT_ID_PRINT_CHARS_W);
                item = cs->nodes[item].c;
                consumed_item = 1;
            }
        }
        { if (has_tab) op_jsr_base(cs, RT_ID_OUT_BUF_FLUSH); else op_jsr(cs, g_cg.rt_print_nl); }
        if (item < 0) {
            if (has_tab) {
                op_jsr_base(cs, RT_ID_OUT_BUF_END);
            }
            break;
        }
        if (!consumed_item) {
            fn_error(cs, DIAG_SEMA, line, "FORMAT lacks edit descriptors for output list");
            return;
        }
        pos = fe->revert_off; /* ANSI F77 13.2.1 format reversion */
    }
}

static void emit_formatted_read(CompilerState *cs, int16_t fmt_idx, int16_t first_item, uint16_t line) {
    const FormatEntry *fe = &cs->formats[fmt_idx];
    const uint8_t *bc = &cs->fmt_bc[fe->bc_off];
    uint16_t len = fe->bc_len;
    uint16_t pos = 0;
    int16_t item = first_item;

    op_jsr_base(cs, RT_ID_READ_LINE);

    while (1) {
        uint16_t grp_rem[4] = {0};
        uint16_t grp_pos[4] = {0};
        int gsp = 0;
        int consumed_item = 0;

        while (pos < len) {
            uint8_t op = bc[pos++];
            if (op == FMT_OP_END) {
                break;
            } else if (op == FMT_OP_SLASH) {
                op_jsr_base(cs, RT_ID_READ_LINE);
            } else if (op == FMT_OP_T) {
                uint8_t n = bc[pos++];
                op_lda_imm(cs, (uint16_t)(n > 0 ? (n - 1u) : 0u));
                op_sta_dp(cs, DP_FCOL);
            } else if (op == FMT_OP_TL) {
                uint8_t n = bc[pos++];
                uint16_t b_ok;
                op_lda_dp(cs, DP_FCOL);
                op_sec(cs);
                em8(cs, 0xE9); em16(cs, n);
                b_ok = br_begin(cs, 0xB0);
                op_lda_imm(cs, 0);
                br_end(b_ok);
                op_sta_dp(cs, DP_FCOL);
            } else if (op == FMT_OP_X || op == FMT_OP_TR) {
                uint8_t n = bc[pos++];
                op_lda_dp(cs, DP_FCOL);
                op_clc(cs);
                em8(cs, 0x69); em16(cs, n);
                op_sta_dp(cs, DP_FCOL);
            } else if (op == FMT_OP_LIT) {
                uint8_t slen = bc[pos++];
                pos = (uint16_t)(pos + slen);
            } else if (op == FMT_OP_GRP_START) {
                uint8_t rep = bc[pos++];
                uint16_t skip = (uint16_t)bc[pos] | ((uint16_t)bc[pos + 1] << 8);
                pos = (uint16_t)(pos + 2u);
                if (rep == 0) {
                    pos = (uint16_t)(pos + skip);
                } else {
                    grp_rem[gsp] = rep;
                    grp_pos[gsp] = pos;
                    gsp++;
                }
            } else if (op == FMT_OP_GRP_END) {
                if (gsp > 0) {
                    if (grp_rem[gsp - 1] > 1) {
                        grp_rem[gsp - 1]--;
                        pos = grp_pos[gsp - 1];
                    } else {
                        gsp--;
                    }
                }
            } else if (op == FMT_OP_I) {
                uint8_t w = bc[pos++];
                pos++; /* skip m on input */
                if (item < 0) break;
                if (cs->nodes[item].type == TY_INT32) {
                    op_lda_imm(cs, w);
                    op_sta_dp(cs, DP_FWID);
                    op_jsr_n32(cs, N32_ID_READ_I32_W);
                    emit_store_lvalue32(cs, item);
                } else if (cs->nodes[item].type == TY_INT16) {
                    op_lda_imm(cs, w);
                    op_sta_dp(cs, DP_T0);
                    op_jsr_base(cs, RT_ID_READ_I16_W);
                    emit_store_lvalue(cs, item);
                } else {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'I' edit descriptor requires INTEGER variable");
                    return;
                }
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_F || op == FMT_OP_E) {
                uint8_t w = bc[pos++];
                uint8_t d = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_REAL32) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'F/E' edit descriptor requires REAL variable");
                    return;
                }
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_FWID);
                op_lda_imm(cs, d);
                op_sta_dp(cs, DP_FDEC);
                op_jsr_n32(cs, N32_ID_READ_F32_W);
                emit_store_lvalue32(cs, item);
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_L) {
                uint8_t w = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_LOGICAL16) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'L' edit descriptor requires LOGICAL variable");
                    return;
                }
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_T0);
                op_jsr_base(cs, RT_ID_READ_BOOL_W);
                emit_store_lvalue(cs, item);
                item = cs->nodes[item].c;
                consumed_item = 1;
            } else if (op == FMT_OP_A) {
                uint8_t w = bc[pos++];
                if (item < 0) break;
                if (cs->nodes[item].type != TY_CHAR) {
                    fn_error(cs, DIAG_SEMA, line, "FORMAT 'A' edit descriptor requires CHARACTER variable");
                    return;
                }
                emit_char_expr(cs, item);
                op_sta_dp(cs, DP_SPTR0);
                op_lda_dp(cs, DP_T0);
                op_sta_dp(cs, DP_SLEN0);
                op_lda_imm(cs, w);
                op_sta_dp(cs, DP_T0);
                op_jsr_base(cs, RT_ID_READ_CHARS_W);
                item = cs->nodes[item].c;
                consumed_item = 1;
            }
        }
        if (item < 0) {
            break;
        }
        if (!consumed_item) {
            fn_error(cs, DIAG_SEMA, line, "FORMAT lacks edit descriptors for input list");
            return;
        }
        op_jsr_base(cs, RT_ID_READ_LINE);
        pos = fe->revert_off;
    }
}

/* ---- Phase 5B-3 SD-DOS File I/O Codegen Helpers ---- */

static uint16_t cg_jmp_begin(CompilerState *cs) {
    uint16_t patch_off;
    em8(cs, 0x4C); /* JMP abs16 */
    patch_off = g_cg.pc;
    em16(cs, 0x0000);
    return patch_off;
}

static void cg_jmp_end(uint16_t patch_off) {
    uint16_t target = g_cg.pc;
    g_cg.code[patch_off]     = (uint8_t)(target & 0xFFu);
    g_cg.code[patch_off + 1] = (uint8_t)((target >> 8) & 0xFFu);
}

static void cg_emit_lbl_jmp(CompilerState *cs, uint32_t lbl_num) {
    int16_t lidx;
    if (lbl_num == 0) return;
    lidx = lbl_get_or_add(cs, lbl_num);
    em8(cs, 0x4C);
    if (cs->fixup_count < FN_MAX_FIXUPS) {
        cs->fixups[cs->fixup_count].patch_off = g_cg.pc;
        cs->fixups[cs->fixup_count].target_idx = (uint16_t)lidx;
        cs->fixups[cs->fixup_count].fixup_kind = FIX_LABEL_ABS16;
        cs->fixup_count++;
    }
    em16(cs, 0x0000);
}

static int cg_char_lit_eq(const CompilerState *cs, int16_t nd_idx, const char *kw) {
    const char *s;
    size_t len, i = 0;
    if (nd_idx < 0 || cs->nodes[nd_idx].kind != ND_STR) return 0;
    s = &cs->str_pool[cs->nodes[nd_idx].ival];
    len = strlen(s);
    while (len > 0 && s[len - 1] == ' ') len--;
    while (kw[i] && i < len) {
        char c = s[i];
        if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
        if (c != kw[i]) return 0;
        i++;
    }
    return (kw[i] == '\0' && i == len);
}

static void io_emit_unit_plus1_to_t0(CompilerState *cs, int16_t unit_nd) {
    if (cs->nodes[unit_nd].type == TY_INT32) {
        emit_expr32(cs, unit_nd, TY_INT32);
        op_lda_dp(cs, 0x20); /* DP_N0_LO */
    } else {
        emit_expr(cs, unit_nd);
    }
    em8(cs, 0x1A); /* INC A: unit 0 -> 1, unit 10 -> 11 (0 reserved for free slot) */
    op_sta_dp(cs, DP_T0);
}

/* Stage CHARACTER expression file_nd into FORT_SD_CMD_BUF (trim trailing spaces, NUL-terminate, max 15 chars) */
static void io_stage_filename(CompilerState *cs, int16_t file_nd) {
    uint16_t p_loop, p_done_len, p_done_max, p_trim, p_trim_zero, p_trim_done;
    emit_char_expr(cs, file_nd);
    op_sta_dp(cs, DP_SPTR0);
    op_lda_dp(cs, DP_T0);
    op_sta_dp(cs, DP_SLEN0);

    em8(cs, 0xA0); em16(cs, 0x0000);    /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0x98);                      /* TYA */
    em8(cs, 0xC5); em8(cs, DP_SLEN0);   /* CMP dp:SLEN0 */
    p_done_len = br_begin(cs, 0xB0);    /* BCS copy_done */
    em8(cs, 0xC0); em16(cs, 0x000F);    /* CPY #15 */
    p_done_max = br_begin(cs, 0xB0);    /* BCS copy_done */
    em8(cs, 0xBB);                      /* TYX */
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 (8-bit A; X/Y 16-bit) */
    em8(cs, 0xB1); em8(cs, DP_SPTR0);   /* LDA (dp:SPTR0),Y */
    em8(cs, 0x9F); em8(cs, (uint8_t)(FORT_SD_CMD_BUF & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 16) & 0xFFu));                    /* STA long:SD_CMD_BUF,X */
    em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
    em8(cs, 0xC8);                      /* INY */
    br_back(cs, 0x80, p_loop);          /* BRA p_loop */
    br_end(p_done_len);
    br_end(p_done_max);

    /* Trim trailing spaces (' ', 0x20) */
    p_trim = g_cg.pc;
    em8(cs, 0xC0); em16(cs, 0x0000);    /* CPY #0 */
    p_trim_zero = br_begin(cs, 0xF0);   /* BEQ trim_done */
    em8(cs, 0x88);                      /* DEY */
    em8(cs, 0xBB);                      /* TYX */
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
    em8(cs, 0xBF); em8(cs, (uint8_t)(FORT_SD_CMD_BUF & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 16) & 0xFFu));                    /* LDA long:SD_CMD_BUF,X */
    em8(cs, 0xC9); em8(cs, 0x20);       /* CMP #' ' */
    em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
    p_trim_done = br_begin(cs, 0xD0);   /* BNE restore_y */
    br_back(cs, 0x80, p_trim);          /* BRA p_trim */
    br_end(p_trim_done);
    em8(cs, 0xC8);                      /* INY (keep non-space char) */
    br_end(p_trim_zero);

    /* NUL-terminate at FORT_SD_CMD_BUF,X */
    em8(cs, 0xBB);                      /* TYX */
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
    em8(cs, 0xA9); em8(cs, 0x00);       /* LDA #$00 (2-byte 8-bit imm!) */
    em8(cs, 0x9F); em8(cs, (uint8_t)(FORT_SD_CMD_BUF & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 16) & 0xFFu));                    /* STA long:SD_CMD_BUF,X */
    em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
}

/* Copy 16 bytes between FORT_SD_CMD_BUF and unit_tbl[DP_T3 + 4 .. +19].
 * to_slot=1: SD_CMD_BUF -> slot (OPEN); to_slot=0: slot -> SD_CMD_BUF (CLOSE DELETE). */
static void io_copy_slot_name(CompilerState *cs, int to_slot) {
    uint16_t p_loop;
    op_lda_dp(cs, DP_T3);
    op_clc(cs);
    em8(cs, 0x69); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 4u));
    op_sta_dp(cs, DP_PTR);              /* DP_PTR = &unit_tbl[slot].name[0] */
    em8(cs, 0xA0); em16(cs, 0x0000);    /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0xBB);                      /* TYX */
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
    if (to_slot) {
        em8(cs, 0xBF); em8(cs, (uint8_t)(FORT_SD_CMD_BUF & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 16) & 0xFFu));                /* LDA long:SD_CMD_BUF,X */
        em8(cs, 0x91); em8(cs, DP_PTR); /* STA (dp:PTR),Y */
    } else {
        em8(cs, 0xB1); em8(cs, DP_PTR); /* LDA (dp:PTR),Y */
        em8(cs, 0x9F); em8(cs, (uint8_t)(FORT_SD_CMD_BUF & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_CMD_BUF >> 16) & 0xFFu));                /* STA long:SD_CMD_BUF,X */
    }
    em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
    em8(cs, 0xC8);                      /* INY */
    em8(cs, 0xC0); em16(cs, 0x0010);    /* CPY #16 */
    br_back(cs, 0xD0, p_loop);          /* BNE p_loop */
}

/* Set FORT_SD_ACTIVE_FD = (DP_T3 == 0) ? 0 : 1 */
static void io_set_active_fd_from_t3(CompilerState *cs) {
    uint16_t br_s1, br_done;
    op_lda_dp(cs, DP_T3);
    br_s1 = br_begin(cs, 0xD0);         /* BNE slot1 */
    op_lda_imm(cs, 0x0000);
    br_done = br_begin(cs, 0x80);
    br_end(br_s1);
    op_lda_imm(cs, 0x0001);
    br_end(br_done);
    em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
    em8(cs, 0x8F); em8(cs, (uint8_t)(FORT_SD_ACTIVE_FD & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_ACTIVE_FD >> 8) & 0xFFu)); em8(cs, (uint8_t)((FORT_SD_ACTIVE_FD >> 16) & 0xFFu));                /* STA long:SD_ACTIVE_FD */
    em8(cs, 0xC2); em8(cs, 0x30);       /* REP #$30 */
}

/* Lookup unit_num+1 (in DP_T0) in 2-slot table (Y=0 or Y=20).
 * Exit: C=0 -> found at Y (0 or 20), DP_T3=Y;
 *       C=1 -> not found; Y=first free slot (0 or 20), or Y=40 if full; DP_T3=Y. */
static void io_emit_lookup_unit(CompilerState *cs) {
    uint16_t b_m0, b_m1, b_f0, b_f1, b_ok0, b_ok1, b_f0_go, b_f1_go;
    em8(cs, 0xA0); em16(cs, 0x0000);    /* LDY #0 */
    em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
    em8(cs, 0xC5); em8(cs, DP_T0);
    b_m0 = br_begin(cs, 0xD0);          /* BNE check_slot1 */
    em8(cs, 0x84); em8(cs, DP_T3);      /* STY dp:T3 */
    em8(cs, 0x18);                      /* CLC (found slot 0) */
    b_ok0 = br_begin(cs, 0x80);

    br_end(b_m0);
    em8(cs, 0xA0); em16(cs, 20u);       /* LDY #20 */
    em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
    em8(cs, 0xC5); em8(cs, DP_T0);
    b_m1 = br_begin(cs, 0xD0);          /* BNE find_free */
    em8(cs, 0x84); em8(cs, DP_T3);      /* STY dp:T3 */
    em8(cs, 0x18);                      /* CLC (found slot 1) */
    b_ok1 = br_begin(cs, 0x80);

    br_end(b_m1);
    em8(cs, 0xA0); em16(cs, 0x0000);    /* LDY #0 */
    em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
    b_f0 = br_begin(cs, 0xD0);          /* BNE check_free1 */
    em8(cs, 0x84); em8(cs, DP_T3);
    em8(cs, 0x38);                      /* SEC (not found; free slot 0) */
    b_f0_go = br_begin(cs, 0x80);

    br_end(b_f0);
    em8(cs, 0xA0); em16(cs, 20u);       /* LDY #20 */
    em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
    b_f1 = br_begin(cs, 0xD0);          /* BNE table_full */
    em8(cs, 0x84); em8(cs, DP_T3);
    em8(cs, 0x38);                      /* SEC (not found; free slot 1) */
    b_f1_go = br_begin(cs, 0x80);

    br_end(b_f1);
    em8(cs, 0xA0); em16(cs, 40u);       /* LDY #40 (full) */
    em8(cs, 0x84); em8(cs, DP_T3);
    em8(cs, 0x38);                      /* SEC */

    br_end(b_ok0);
    br_end(b_ok1);
    br_end(b_f0_go);
    br_end(b_f1_go);
}

/* Store 16-bit signed status value (val) into sp->iostat_expr (INT16 or INT32 scalar/array/dummy) */
static void io_store_iostat_imm(CompilerState *cs, const IoSpec *sp, uint16_t val) {
    if (sp->iostat_expr < 0) return;
    if (cs->nodes[sp->iostat_expr].type == TY_INT32) {
        emit_lvalue_addr(cs, sp->iostat_expr);
        op_sta_dp(cs, DP_PTR);
        op_lda_imm(cs, val);
        em8(cs, 0x92); em8(cs, DP_PTR); /* STA (dp:PTR) */
        op_lda_imm(cs, (val & 0x8000u) ? 0xFFFFu : 0x0000u);
        em8(cs, 0xA0); em16(cs, 2u);    /* LDY #2 */
        em8(cs, 0x91); em8(cs, DP_PTR); /* STA (dp:PTR),Y */
    } else {
        op_lda_imm(cs, val);
        emit_store_lvalue(cs, sp->iostat_expr);
    }
}

#ifdef FORT_TARGET_FUZIX
static void fuzix_emit_nd_open(CompilerState *cs, const IoSpec *sp);
static void fuzix_emit_nd_close(CompilerState *cs, const IoSpec *sp);
static void fuzix_emit_nd_rewind(CompilerState *cs, const IoSpec *sp);
static void fuzix_emit_nd_endfile(CompilerState *cs, const IoSpec *sp);
static void fuzix_emit_nd_backspace(CompilerState *cs, const IoSpec *sp);
static void fuzix_emit_nd_inquire(CompilerState *cs, const IoSpec *sp);
static void fuzix_emit_select_unit(CompilerState *cs, const IoSpec *sp, int is_read);
#endif

static void cg_emit_nd_open(CompilerState *cs, const AstNode *nd) {
    int16_t sp_idx = nd->a;
    const IoSpec *sp;
    uint16_t jmp_err_full, jmp_err_open, jmp_done;

    if (sp_idx < 0 || (uint16_t)sp_idx >= cs->io_spec_count) {
        fn_error(cs, DIAG_SEMA, nd->line, "Invalid IoSpec index in OPEN");
        return;
    }
    sp = &cs->io_specs[sp_idx];
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_nd_open(cs, sp); return; }
#endif

    /* Stage FILE= first (emit_char_expr uses DP_T0), then evaluate UNIT+1 into DP_T0 */
    io_stage_filename(cs, sp->file_expr);
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    io_emit_lookup_unit(cs);

    /* If DP_T3 >= 40 (no free slot), jump to open_err */
    op_lda_dp(cs, DP_T3);
    em8(cs, 0xC9); em16(cs, 40u);
    {
        uint16_t br_has_slot = br_begin(cs, 0x90); /* BCC has_slot */
        jmp_err_full = cg_jmp_begin(cs);
        br_end(br_has_slot);
    }

    /* Preserve DP_T0 (unit_num+1) across SD-DOS calls on stack */
    op_lda_dp(cs, DP_T0);
    op_pha(cs);
    io_set_active_fd_from_t3(cs);
    em8(cs, 0x64); em8(cs, DP_LAST_CR); /* Reset line-reader CR latch on new file open */

    if (sp->status_expr >= 0 && cs->nodes[sp->status_expr].kind == ND_STR &&
        (cg_char_lit_eq(cs, sp->status_expr, "NEW") ||
         cg_char_lit_eq(cs, sp->status_expr, "REPLACE"))) {
        op_jsl_sddos(cs, VEC_SD_OPEN_OUT);
        em8(cs, 0xC2); em8(cs, 0x30);
        {
            uint16_t br_ok = br_begin(cs, 0x90); /* BCC ok */
            op_pla(cs);
            jmp_err_open = cg_jmp_begin(cs);
            br_end(br_ok);
        }
        em8(cs, 0xA4); em8(cs, DP_T3);  /* LDY dp:T3 */
        op_lda_imm(cs, 0x0001);         /* is_out = 1 */
        em8(cs, 0x99); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
        op_pla(cs);                     /* unit_num + 1 */
        em8(cs, 0x99); em16(cs, g_cg.unit_tbl_off);
    } else if (sp->status_expr >= 0 && cs->nodes[sp->status_expr].kind == ND_STR &&
               cg_char_lit_eq(cs, sp->status_expr, "OLD")) {
        op_jsl_sddos(cs, VEC_SD_OPEN_IN);
        em8(cs, 0xC2); em8(cs, 0x30);
        {
            uint16_t br_ok = br_begin(cs, 0x90);
            op_pla(cs);
            jmp_err_open = cg_jmp_begin(cs);
            br_end(br_ok);
        }
        em8(cs, 0xA4); em8(cs, DP_T3);
        op_lda_imm(cs, 0x0000);         /* is_out = 0 */
        em8(cs, 0x99); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
        op_pla(cs);
        em8(cs, 0x99); em16(cs, g_cg.unit_tbl_off);
    } else {
        /* UNKNOWN or omitted STATUS=: try OPEN_IN, fallback to OPEN_OUT */
        uint16_t jmp_opened_in;
        op_jsl_sddos(cs, VEC_SD_OPEN_IN);
        em8(cs, 0xC2); em8(cs, 0x30);
        {
            uint16_t br_try_out = br_begin(cs, 0xB0); /* BCS try_out */
            em8(cs, 0xA4); em8(cs, DP_T3);
            op_lda_imm(cs, 0x0000);     /* is_out = 0 */
            em8(cs, 0x99); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
            op_pla(cs);
            em8(cs, 0x99); em16(cs, g_cg.unit_tbl_off);
            jmp_opened_in = cg_jmp_begin(cs);
            br_end(br_try_out);
        }
        op_jsl_sddos(cs, VEC_SD_OPEN_OUT);
        em8(cs, 0xC2); em8(cs, 0x30);
        {
            uint16_t br_ok2 = br_begin(cs, 0x90);
            op_pla(cs);
            jmp_err_open = cg_jmp_begin(cs);
            br_end(br_ok2);
        }
        em8(cs, 0xA4); em8(cs, DP_T3);
        op_lda_imm(cs, 0x0001);         /* is_out = 1 */
        em8(cs, 0x99); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
        op_pla(cs);
        em8(cs, 0x99); em16(cs, g_cg.unit_tbl_off);
        cg_jmp_end(jmp_opened_in);
    }

    /* Save 16-byte filename into slot table for CLOSE(..., STATUS='DELETE') */
    io_copy_slot_name(cs, 1);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    /* open_err: */
    cg_jmp_end(jmp_err_full);
    cg_jmp_end(jmp_err_open);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) {
        cg_emit_lbl_jmp(cs, sp->err_label);
    }
    cg_jmp_end(jmp_done);
}

static void cg_emit_nd_close(CompilerState *cs, const AstNode *nd) {
    int16_t sp_idx = nd->a;
    const IoSpec *sp;
    uint16_t jmp_not_open, jmp_err, jmp_done;
    int is_delete;

    if (sp_idx < 0 || (uint16_t)sp_idx >= cs->io_spec_count) {
        fn_error(cs, DIAG_SEMA, nd->line, "Invalid IoSpec index in CLOSE");
        return;
    }
    sp = &cs->io_specs[sp_idx];
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_nd_close(cs, sp); return; }
#endif
    is_delete = (sp->status_expr >= 0 && cs->nodes[sp->status_expr].kind == ND_STR &&
                 cg_char_lit_eq(cs, sp->status_expr, "DELETE"));

    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    io_emit_lookup_unit(cs);
    {
        uint16_t br_found = br_begin(cs, 0x90); /* BCC found */
        /* F77 12.10.2: CLOSE on an unconnected unit is a valid no-op (IOSTAT=0) */
        jmp_not_open = cg_jmp_begin(cs);
        br_end(br_found);
    }

    io_set_active_fd_from_t3(cs);
    em8(cs, 0x64); em8(cs, DP_LAST_CR);

    /* Branch on is_out at unit_tbl_off+2,Y */
    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0xB9); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
    {
        uint16_t br_out = br_begin(cs, 0xD0); /* BNE close_out */
        uint16_t br_join;
        op_jsl_sddos(cs, VEC_SD_CLOSE_IN);
        br_join = br_begin(cs, 0x80);
        br_end(br_out);
        op_jsl_sddos(cs, VEC_SD_CLOSE_OUT);
        br_end(br_join);
    }
    em8(cs, 0xC2); em8(cs, 0x30);
    {
        uint16_t br_ok = br_begin(cs, 0x90); /* BCC ok */
        jmp_err = cg_jmp_begin(cs);
        br_end(br_ok);
    }

    if (is_delete) {
        io_copy_slot_name(cs, 0);       /* Restore saved filename into FORT_SD_CMD_BUF */
        op_jsl_sddos(cs, VEC_SD_UNLINK);
        em8(cs, 0xC2); em8(cs, 0x30);
    }

    /* Mark slot free: unit_tbl[DP_T3] = 0 */
    em8(cs, 0xA4); em8(cs, DP_T3);
    op_lda_imm(cs, 0x0000);
    em8(cs, 0x99); em16(cs, g_cg.unit_tbl_off);

    cg_jmp_end(jmp_not_open);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_err);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) {
        cg_emit_lbl_jmp(cs, sp->err_label);
    }
    cg_jmp_end(jmp_done);
}


/* Emit long STA/LDA helper bytes for FORT_SD_CMD_BUF + off */
static void em_sd_cmd_long(CompilerState *cs, uint8_t opcode, uint16_t off) {
    uint32_t addr = (uint32_t)FORT_SD_CMD_BUF + (uint32_t)off;
    em8(cs, opcode);
    em8(cs, (uint8_t)(addr & 0xFFu));
    em8(cs, (uint8_t)((addr >> 8) & 0xFFu));
    em8(cs, (uint8_t)((addr >> 16) & 0xFFu));
}

/* Flush an output slot (DP_T3 = 0 or 20, FORT_SD_ACTIVE_FD already set) to disk
 * via VEC_SD_CLOSE_OUT, restore saved filename into SD_CMD_BUF, reopen via VEC_SD_OPEN_IN,
 * and mark unit_tbl[DP_T3].is_out = 0. Leaves C=1 on error, C=0 on success ( positioned at 0 ). */
static void io_emit_flush_out_to_in(CompilerState *cs) {
    uint16_t br_close_ok, br_open_ok, br_done;
    op_jsl_sddos(cs, VEC_SD_CLOSE_OUT);
    em8(cs, 0xC2); em8(cs, 0x30);
    br_close_ok = br_begin(cs, 0x90);       /* BCC close_ok */
    br_done = br_begin(cs, 0x80);           /* BRA done (C=1) */
    br_end(br_close_ok);

    io_copy_slot_name(cs, 0);               /* unit_tbl[DP_T3].name -> FORT_SD_CMD_BUF */
    op_jsl_sddos(cs, VEC_SD_OPEN_IN);
    em8(cs, 0xC2); em8(cs, 0x30);
    br_open_ok = br_begin(cs, 0x90);        /* BCC open_ok */
    /* If reopen failed, mark slot free so unit_tbl stays consistent */
    em8(cs, 0xA4); em8(cs, DP_T3);
    op_lda_imm(cs, 0x0000);
    em8(cs, 0x99); em16(cs, g_cg.unit_tbl_off);
    em8(cs, 0x38);                          /* SEC */
    {
        uint16_t br_err_out = br_begin(cs, 0x80);
        br_end(br_open_ok);
        em8(cs, 0xA4); em8(cs, DP_T3);
        op_lda_imm(cs, 0x0000);
        em8(cs, 0x99); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u)); /* is_out = 0 */
        em8(cs, 0x18);                      /* CLC */
        br_end(br_err_out);
    }
    br_end(br_done);
}

/* Store 32-bit pos from DP_A32_LO:HI into SD_CMD_BUF[0..3], whence (imm8) into SD_CMD_BUF[4],
 * and invoke VEC_SD_SEEK. Leaves Carry from VEC_SD_SEEK. */
static void io_emit_seek_dp32(CompilerState *cs, uint8_t whence) {
    op_lda_dp(cs, DP_A32_LO);
    em_sd_cmd_long(cs, 0x8F, 0u);
    op_lda_dp(cs, DP_A32_HI);
    em_sd_cmd_long(cs, 0x8F, 2u);
    em8(cs, 0xE2); em8(cs, 0x20);           /* SEP #$20 */
    em8(cs, 0xA9); em8(cs, whence);         /* LDA #whence */
    em_sd_cmd_long(cs, 0x8F, 4u);
    em8(cs, 0xC2); em8(cs, 0x30);           /* REP #$30 */
    op_jsl_sddos(cs, VEC_SD_SEEK);
    em8(cs, 0xC2); em8(cs, 0x30);           /* REP #$30 (preserves C) */
}

/* Decrement 32-bit unsigned value in DP_A32_LO:HI by 1 */
static void io_emit_dec_dp32(CompilerState *cs) {
    uint16_t br_no_borrow;
    op_lda_dp(cs, DP_A32_LO);
    br_no_borrow = br_begin(cs, 0xD0);      /* BNE no_borrow */
    em8(cs, 0xC6); em8(cs, DP_A32_HI);      /* DEC dp:A32_HI */
    br_end(br_no_borrow);
    em8(cs, 0xC6); em8(cs, DP_A32_LO);      /* DEC dp:A32_LO */
}

/* Store A (16-bit signed/unsigned) into an INT16 or INT32 lvalue (zero/sign-extended) */
static void io_store_int_acc(CompilerState *cs, int16_t lv_nd, int sign_ext) {
    if (lv_nd < 0) return;
    if (cs->nodes[lv_nd].type == TY_INT32) {
        uint16_t br_pos, br_join;
        op_sta_dp(cs, DP_T2);
        emit_lvalue_addr(cs, lv_nd);
        op_sta_dp(cs, DP_PTR);
        op_lda_dp(cs, DP_T2);
        em8(cs, 0x92); em8(cs, DP_PTR);     /* STA (dp:PTR) */
        if (sign_ext) {
            br_pos = br_begin(cs, 0x10);    /* BPL pos */
            op_lda_imm(cs, 0xFFFFu);
            br_join = br_begin(cs, 0x80);
            br_end(br_pos);
            op_lda_imm(cs, 0x0000u);
            br_end(br_join);
        } else {
            op_lda_imm(cs, 0x0000u);
        }
        em8(cs, 0xA0); em16(cs, 2u);
        em8(cs, 0x91); em8(cs, DP_PTR);     /* STA (dp:PTR),Y */
    } else {
        emit_store_lvalue(cs, lv_nd);
    }
}

/* Copy NUL-terminated string at DP_SPTR0 into CHARACTER lvalue lv_nd, blank-padded */
static void io_store_cstr_to_char_lv(CompilerState *cs, int16_t lv_nd) {
    uint16_t p_loop, br_pad, br_next, br_done;
    if (lv_nd < 0) return;
    emit_char_expr(cs, lv_nd);              /* A = dst addr, DP_T0 = dst len */
    op_sta_dp(cs, DP_PTR);
    op_lda_dp(cs, DP_T0);
    op_sta_dp(cs, DP_SLEN0);
    em8(cs, 0x64); em8(cs, DP_T2);          /* DP_T2 = 0 (1 once NUL seen) */
    em8(cs, 0xA0); em16(cs, 0x0000u);       /* LDY #0 */
    p_loop = g_cg.pc;
    em8(cs, 0x98);                          /* TYA */
    em8(cs, 0xC5); em8(cs, DP_SLEN0);       /* CMP dp:SLEN0 */
    br_done = br_begin(cs, 0xB0);           /* BCS done */
    op_lda_dp(cs, DP_T2);
    br_pad = br_begin(cs, 0xD0);            /* BNE pad_space */
    em8(cs, 0xE2); em8(cs, 0x20);           /* SEP #$20 */
    em8(cs, 0xB1); em8(cs, DP_SPTR0);       /* LDA (dp:SPTR0),Y */
    {
        uint16_t br_non_nul = br_begin(cs, 0xD0); /* BNE write_ch */
        em8(cs, 0xC2); em8(cs, 0x20);       /* REP #$20 */
        em8(cs, 0xE6); em8(cs, DP_T2);      /* INC dp:T2 (latch NUL) */
        em8(cs, 0xE2); em8(cs, 0x20);       /* SEP #$20 */
        em8(cs, 0xA9); em8(cs, 0x20);       /* LDA #' ' */
        br_end(br_non_nul);
    }
    em8(cs, 0x91); em8(cs, DP_PTR);         /* STA (dp:PTR),Y */
    em8(cs, 0xC2); em8(cs, 0x20);           /* REP #$20 */
    br_next = br_begin(cs, 0x80);           /* BRA next */

    br_end(br_pad);
    em8(cs, 0xE2); em8(cs, 0x20);           /* SEP #$20 */
    em8(cs, 0xA9); em8(cs, 0x20);           /* LDA #' ' */
    em8(cs, 0x91); em8(cs, DP_PTR);         /* STA (dp:PTR),Y */
    em8(cs, 0xC2); em8(cs, 0x20);           /* REP #$20 */

    br_end(br_next);
    em8(cs, 0xC8);                          /* INY */
    br_back(cs, 0x80, p_loop);
    br_end(br_done);
    em8(cs, 0xC2); em8(cs, 0x30);           /* REP #$30 */
}

/* Store literal ASCII string lit into CHARACTER lvalue lv_nd, blank-padded */
static void io_store_lit_to_char_lv(CompilerState *cs, int16_t lv_nd, const char *lit) {
    uint16_t p_str, br_over;
    size_t i, n;
    if (lv_nd < 0) return;
    n = strlen(lit);
    br_over = br_begin(cs, 0x80);           /* BRA over_lit */
    p_str = g_cg.pc;
    for (i = 0; i <= n; i++) em8(cs, (uint8_t)lit[i]);
    br_end(br_over);
    op_lda_imm(cs, p_str);
    op_sta_dp(cs, DP_SPTR0);
    io_store_cstr_to_char_lv(cs, lv_nd);
}

/* ANSI F77 12.10.4.3: REWIND u / REWIND ([UNIT=]u, IOSTAT=, ERR=) */
static void cg_emit_nd_rewind(CompilerState *cs, const AstNode *nd) {
    int16_t sp_idx = nd->a;
    const IoSpec *sp;
    uint16_t jmp_neg_err, jmp_not_open, jmp_io_err, jmp_done;

    if (sp_idx < 0 || (uint16_t)sp_idx >= cs->io_spec_count) {
        fn_error(cs, DIAG_SEMA, nd->line, "Invalid IoSpec index in REWIND");
        return;
    }
    sp = &cs->io_specs[sp_idx];
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_nd_rewind(cs, sp); return; }
#endif

    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    /* Reject negative unit (u < 0 -> u+1 <= 0 signed) */
    op_lda_dp(cs, DP_T0);
    {
        uint16_t br_non_zero = br_begin(cs, 0xD0); /* BNE check_sign */
        jmp_neg_err = cg_jmp_begin(cs);
        br_end(br_non_zero);
    }
    {
        uint16_t br_pos = br_begin(cs, 0x10);      /* BPL unit_ok */
        uint16_t jmp_neg2 = cg_jmp_begin(cs);
        br_end(br_pos);
        io_emit_lookup_unit(cs);
        {
            uint16_t br_found = br_begin(cs, 0x90); /* BCC found */
            /* Unconnected non-negative unit: F77 valid no-op (IOSTAT=0) */
            jmp_not_open = cg_jmp_begin(cs);
            br_end(br_found);
        }

        io_set_active_fd_from_t3(cs);
        em8(cs, 0x64); em8(cs, DP_LAST_CR);

        /* Check is_out at unit_tbl_off + 2, Y */
        em8(cs, 0xA4); em8(cs, DP_T3);
        em8(cs, 0xB9); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
        {
            uint16_t br_is_out = br_begin(cs, 0xD0); /* BNE is_out */
            uint16_t br_join;
            op_jsr(cs, g_cg.rt_io_seek_zero);
            br_join = br_begin(cs, 0x80);
            br_end(br_is_out);
            io_emit_flush_out_to_in(cs);
            br_end(br_join);
        }
        {
            uint16_t br_ok = br_begin(cs, 0x90);     /* BCC ok */
            jmp_io_err = cg_jmp_begin(cs);
            br_end(br_ok);
        }

        cg_jmp_end(jmp_not_open);
        io_store_iostat_imm(cs, sp, 0x0000u);
        jmp_done = cg_jmp_begin(cs);

        cg_jmp_end(jmp_neg_err);
        cg_jmp_end(jmp_neg2);
        cg_jmp_end(jmp_io_err);
        io_store_iostat_imm(cs, sp, 0x0001u);
        if (sp->err_label != 0) {
            cg_emit_lbl_jmp(cs, sp->err_label);
        }
        cg_jmp_end(jmp_done);
    }
}

/* ANSI F77 12.10.4.2: ENDFILE u / ENDFILE ([UNIT=]u, IOSTAT=, ERR=) */
static void cg_emit_nd_endfile(CompilerState *cs, const AstNode *nd) {
    int16_t sp_idx = nd->a;
    const IoSpec *sp;
    uint16_t jmp_err1, jmp_err2, jmp_err3, jmp_done;

    if (sp_idx < 0 || (uint16_t)sp_idx >= cs->io_spec_count) {
        fn_error(cs, DIAG_SEMA, nd->line, "Invalid IoSpec index in ENDFILE");
        return;
    }
    sp = &cs->io_specs[sp_idx];
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_nd_endfile(cs, sp); return; }
#endif

    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_lda_dp(cs, DP_T0);
    {
        uint16_t br_nz = br_begin(cs, 0xD0);
        jmp_err1 = cg_jmp_begin(cs);
        br_end(br_nz);
    }
    {
        uint16_t br_pos = br_begin(cs, 0x10);
        jmp_err2 = cg_jmp_begin(cs);
        br_end(br_pos);
    }

    io_emit_lookup_unit(cs);
    {
        uint16_t br_found = br_begin(cs, 0x90);      /* BCC found */
        jmp_err3 = cg_jmp_begin(cs);                 /* Unconnected on SD-DOS -> error */
        br_end(br_found);
    }

    io_set_active_fd_from_t3(cs);
    em8(cs, 0x64); em8(cs, DP_LAST_CR);

    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0xB9); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
    {
        uint16_t br_in = br_begin(cs, 0xF0);         /* BEQ already_in */
        io_emit_flush_out_to_in(cs);
        {
            uint16_t br_fl_ok = br_begin(cs, 0x90);
            uint16_t jmp_fl_err = cg_jmp_begin(cs);
            br_end(br_fl_ok);
            br_end(br_in);
            op_jsr(cs, g_cg.rt_io_seek_end);
            {
                uint16_t br_sk_ok = br_begin(cs, 0x90);
                uint16_t jmp_sk_err = cg_jmp_begin(cs);
                br_end(br_sk_ok);

                io_store_iostat_imm(cs, sp, 0x0000u);
                jmp_done = cg_jmp_begin(cs);

                cg_jmp_end(jmp_err1);
                cg_jmp_end(jmp_err2);
                cg_jmp_end(jmp_err3);
                cg_jmp_end(jmp_fl_err);
                cg_jmp_end(jmp_sk_err);
                io_store_iostat_imm(cs, sp, 0x0001u);
                if (sp->err_label != 0) {
                    cg_emit_lbl_jmp(cs, sp->err_label);
                }
                cg_jmp_end(jmp_done);
            }
        }
    }
}

/* ANSI F77 12.10.4.1: BACKSPACE u / BACKSPACE ([UNIT=]u, IOSTAT=, ERR=) */
static void cg_emit_nd_backspace(CompilerState *cs, const AstNode *nd) {
    int16_t sp_idx = nd->a;
    const IoSpec *sp;
    uint16_t jmp_err1, jmp_err2, jmp_err3, jmp_err4 = 0, jmp_err5, jmp_bof_ok, jmp_done;
    uint16_t p_scan_loop;

    if (sp_idx < 0 || (uint16_t)sp_idx >= cs->io_spec_count) {
        fn_error(cs, DIAG_SEMA, nd->line, "Invalid IoSpec index in BACKSPACE");
        return;
    }
    sp = &cs->io_specs[sp_idx];
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_nd_backspace(cs, sp); return; }
#endif

    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_lda_dp(cs, DP_T0);
    {
        uint16_t br_nz = br_begin(cs, 0xD0);
        jmp_err1 = cg_jmp_begin(cs);
        br_end(br_nz);
    }
    {
        uint16_t br_pos = br_begin(cs, 0x10);
        jmp_err2 = cg_jmp_begin(cs);
        br_end(br_pos);
    }

    io_emit_lookup_unit(cs);
    {
        uint16_t br_found = br_begin(cs, 0x90);
        jmp_err3 = cg_jmp_begin(cs);
        br_end(br_found);
    }

    io_set_active_fd_from_t3(cs);
    em8(cs, 0x64); em8(cs, DP_LAST_CR);

    /* If open for output, flush via CLOSE_OUT + OPEN_IN + SEEK_END first */
    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0xB9); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
    {
        uint16_t br_in = br_begin(cs, 0xF0);         /* BEQ already_in */
        io_emit_flush_out_to_in(cs);
        {
            uint16_t br_fl_ok = br_begin(cs, 0x90);
            jmp_err4 = cg_jmp_begin(cs);
            br_end(br_fl_ok);
        }
        op_jsr(cs, g_cg.rt_io_seek_end);
        br_end(br_in);
    }

    /* Query exact 32-bit pos via SEEK_CUR(0): SD_CMD_BUF[0..3] -> DP_A32_LO:HI */
    em8(cs, 0x64); em8(cs, DP_A32_LO);
    em8(cs, 0x64); em8(cs, DP_A32_HI);
    io_emit_seek_dp32(cs, 1u);                       /* SEEK_CUR(0) */
    {
        uint16_t br_q_ok = br_begin(cs, 0x90);
        jmp_err5 = cg_jmp_begin(cs);
        br_end(br_q_ok);
    }
    em_sd_cmd_long(cs, 0xAF, 0u);                    /* LDA long:SD_CMD_BUF+0 */
    op_sta_dp(cs, DP_A32_LO);
    em_sd_cmd_long(cs, 0xAF, 2u);                    /* LDA long:SD_CMD_BUF+2 */
    op_sta_dp(cs, DP_A32_HI);

    /* If pos == 0: already at BOF -> F77 valid no-op */
    op_lda_dp(cs, DP_A32_LO);
    em8(cs, 0x05); em8(cs, DP_A32_HI);               /* ORA dp:A32_HI */
    {
        uint16_t br_not_bof = br_begin(cs, 0xD0);
        jmp_bof_ok = cg_jmp_begin(cs);
        br_end(br_not_bof);
    }

    /* Step back 1 byte (pos -= 1) over the trailing LF or last char of previous record */
    io_emit_dec_dp32(cs);
    io_emit_seek_dp32(cs, 0u);                       /* SEEK_SET(pos) */
    op_jsl_sddos(cs, VEC_SD_READ_BYTE);
    em8(cs, 0xC2); em8(cs, 0x30);
    em8(cs, 0x29); em16(cs, 0x00FFu);
    em8(cs, 0xC9); em16(cs, 0x000Au);                /* Was byte_at(pos) == LF? */
    {
        uint16_t br_not_lf = br_begin(cs, 0xD0);
        /* Check if pos > 0 and byte_at(pos - 1) == CR; if so, pos -= 1 to step over CR-LF */
        op_lda_dp(cs, DP_A32_LO);
        em8(cs, 0x05); em8(cs, DP_A32_HI);
        {
            uint16_t br_at_zero = br_begin(cs, 0xF0);
            io_emit_dec_dp32(cs);
            io_emit_seek_dp32(cs, 0u);
            op_jsl_sddos(cs, VEC_SD_READ_BYTE);
            em8(cs, 0xC2); em8(cs, 0x30);
            em8(cs, 0x29); em16(cs, 0x00FFu);
            em8(cs, 0xC9); em16(cs, 0x000Du);
            {
                uint16_t br_was_cr = br_begin(cs, 0xF0);
                /* Not CR: restore pos += 1 */
                em8(cs, 0xE6); em8(cs, DP_A32_LO);
                {
                    uint16_t br_nc = br_begin(cs, 0xD0);
                    em8(cs, 0xE6); em8(cs, DP_A32_HI);
                    br_end(br_nc);
                }
                br_end(br_was_cr);
            }
            br_end(br_at_zero);
        }
        br_end(br_not_lf);
    }

    /* Scan backward while pos > 0 until byte_at(pos - 1) is LF or CR */
    p_scan_loop = g_cg.pc;
    op_lda_dp(cs, DP_A32_LO);
    em8(cs, 0x05); em8(cs, DP_A32_HI);
    {
        uint16_t br_pos_gt0 = br_begin(cs, 0xD0);
        uint16_t br_at_bof;
        /* Reached pos == 0: seek to 0 and finish */
        op_jsr(cs, g_cg.rt_io_seek_zero);
        br_at_bof = br_begin(cs, 0x80);

        br_end(br_pos_gt0);
        /* Probe byte at pos - 1 */
        io_emit_dec_dp32(cs);
        io_emit_seek_dp32(cs, 0u);
        op_jsl_sddos(cs, VEC_SD_READ_BYTE);
        em8(cs, 0xC2); em8(cs, 0x30);
        em8(cs, 0x29); em16(cs, 0x00FFu);
        em8(cs, 0xC9); em16(cs, 0x000Au);            /* LF? */
        {
            uint16_t br_hit_lf = br_begin(cs, 0xF0);
            em8(cs, 0xC9); em16(cs, 0x000Du);        /* CR? */
            {
                uint16_t br_hit_cr = br_begin(cs, 0xF0);
                br_back(cs, 0x80, p_scan_loop);      /* Keep scanning backward */
                br_end(br_hit_cr);
            }
            br_end(br_hit_lf);
        }
        /* Hit previous record's CR/LF at (pos - 1): restore pos += 1 and SEEK_SET(pos) */
        em8(cs, 0xE6); em8(cs, DP_A32_LO);
        {
            uint16_t br_nc2 = br_begin(cs, 0xD0);
            em8(cs, 0xE6); em8(cs, DP_A32_HI);
            br_end(br_nc2);
        }
        io_emit_seek_dp32(cs, 0u);
        br_end(br_at_bof);
    }

    cg_jmp_end(jmp_bof_ok);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_err1);
    cg_jmp_end(jmp_err2);
    cg_jmp_end(jmp_err3);
    cg_jmp_end(jmp_err4);
    cg_jmp_end(jmp_err5);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) {
        cg_emit_lbl_jmp(cs, sp->err_label);
    }
    cg_jmp_end(jmp_done);
}

/* Case-insensitive compare of FORT_SD_CMD_BUF against unit_tbl[Y].name (Y = 0 or 20 in DP_T3).
 * Sets DP_T2 = 1 on exact NUL-terminated match, DP_T2 = 0 on mismatch. */
static void io_emit_cmp_cmd_to_slot(CompilerState *cs) {
    uint16_t p_loop, br_mismatch, br_match_end, br_done;
    op_lda_dp(cs, DP_T3);
    op_clc(cs);
    em8(cs, 0x69); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 4u));
    op_sta_dp(cs, DP_PTR);
    em8(cs, 0x64); em8(cs, DP_T2);                   /* DP_T2 = 0 */
    em8(cs, 0xA0); em16(cs, 0x0000u);                /* LDY #0 */

    p_loop = g_cg.pc;
    em8(cs, 0xBB);                                   /* TYX */
    em8(cs, 0xE2); em8(cs, 0x20);                    /* SEP #$20 */
    em_sd_cmd_long(cs, 0xBF, 0u);                    /* LDA long:SD_CMD_BUF,X */
    /* Uppercase A if 'a'..'z' */
    em8(cs, 0xC9); em8(cs, 0x61);
    {
        uint16_t b1 = br_begin(cs, 0x90);
        em8(cs, 0xC9); em8(cs, 0x7B);
        {
            uint16_t b2 = br_begin(cs, 0xB0);
            em8(cs, 0x29); em8(cs, 0xDFu);
            br_end(b2);
        }
        br_end(b1);
    }
    em8(cs, 0x85); em8(cs, DP_T1);                   /* STA dp:T1 (low byte) */
    em8(cs, 0xB1); em8(cs, DP_PTR);                  /* LDA (dp:PTR),Y */
    em8(cs, 0xC9); em8(cs, 0x61);
    {
        uint16_t b3 = br_begin(cs, 0x90);
        em8(cs, 0xC9); em8(cs, 0x7B);
        {
            uint16_t b4 = br_begin(cs, 0xB0);
            em8(cs, 0x29); em8(cs, 0xDFu);
            br_end(b4);
        }
        br_end(b3);
    }
    em8(cs, 0xC5); em8(cs, DP_T1);                   /* CMP dp:T1 */
    em8(cs, 0xC2); em8(cs, 0x20);                    /* REP #$20 */
    br_mismatch = br_begin(cs, 0xD0);                /* BNE mismatch */
    em8(cs, 0xA5); em8(cs, DP_T1);
    em8(cs, 0x29); em16(cs, 0x00FFu);
    br_match_end = br_begin(cs, 0xF0);               /* BEQ both_nul -> match! */
    em8(cs, 0xC8);                                   /* INY */
    em8(cs, 0xC0); em16(cs, 0x0010u);
    br_back(cs, 0x90, p_loop);                       /* BCC p_loop */

    br_end(br_match_end);
    op_lda_imm(cs, 0x0001u);
    op_sta_dp(cs, DP_T2);
    br_done = br_begin(cs, 0x80);

    br_end(br_mismatch);
    br_end(br_done);
    em8(cs, 0xC2); em8(cs, 0x30);
}

/* ANSI F77 12.10.3: INQUIRE (UNIT=u | FILE=fn, EXIST=, OPENED=, NAMED=, NUMBER=, NAME=, ...) */
static void cg_emit_nd_inquire(CompilerState *cs, const AstNode *nd) {
    int16_t sp_idx = nd->a;
    const IoSpec *sp;
    uint16_t jmp_err = 0, jmp_done;
    /* Scratch DP slots during INQUIRE:
     *   DP_C32_LO (0x2C): exist_flag (0 or 1)
     *   DP_C32_HI (0x2E): opened_flag (0 or 1)
     *   DP_D32_LO (0x30): unit_number (signed 16-bit)
     *   DP_D32_HI (0x32): matched slot offset (0 or 20) when opened_flag == 1 */
    const uint8_t dp_ex  = DP_C32_LO;
    const uint8_t dp_op  = DP_C32_HI;
    const uint8_t dp_num = DP_D32_LO;
    const uint8_t dp_slt = DP_D32_HI;

    if (sp_idx < 0 || (uint16_t)sp_idx >= cs->io_spec_count) {
        fn_error(cs, DIAG_SEMA, nd->line, "Invalid IoSpec index in INQUIRE");
        return;
    }
    sp = &cs->io_specs[sp_idx];
#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_nd_inquire(cs, sp); return; }
#endif

    em8(cs, 0x64); em8(cs, dp_ex);
    em8(cs, 0x64); em8(cs, dp_op);
    em8(cs, 0x64); em8(cs, dp_num);
    em8(cs, 0x64); em8(cs, dp_slt);

    if (sp->unit_expr >= 0) {
        uint16_t br_non_neg, br_done_u;
        /* Evaluate unit expression (signed) */
        if (cs->nodes[sp->unit_expr].type == TY_INT32) {
            emit_expr32(cs, sp->unit_expr, TY_INT32);
            op_lda_dp(cs, DP_A32_HI);
            br_non_neg = br_begin(cs, 0x10);         /* BPL non_neg_hi */
            br_done_u = br_begin(cs, 0x80);          /* Negative -> exist=0, opened=0 */
            br_end(br_non_neg);
            op_lda_dp(cs, DP_A32_LO);
        } else {
            uint16_t br_pos16;
            emit_expr(cs, sp->unit_expr);
            br_pos16 = br_begin(cs, 0x10);           /* BPL non_neg16 */
            br_done_u = br_begin(cs, 0x80);
            br_end(br_pos16);
        }
        op_sta_dp(cs, dp_num);
        em8(cs, 0x1A);                               /* INC A -> unit + 1 */
        op_sta_dp(cs, DP_T0);
        op_lda_imm(cs, 0x0001u);
        op_sta_dp(cs, dp_ex);                        /* Valid unit >= 0 exists */

        io_emit_lookup_unit(cs);
        {
            uint16_t br_not_conn = br_begin(cs, 0xB0); /* BCS not_connected */
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, dp_op);
            op_lda_dp(cs, DP_T3);
            op_sta_dp(cs, dp_slt);
            br_end(br_not_conn);
        }
        br_end(br_done_u);

        if (sp->exist_expr >= 0) {
            op_lda_dp(cs, dp_ex);
            emit_store_lvalue(cs, sp->exist_expr);
        }
        if (sp->opened_expr >= 0) {
            op_lda_dp(cs, dp_op);
            emit_store_lvalue(cs, sp->opened_expr);
        }
        if (sp->named_expr >= 0) {
            op_lda_dp(cs, dp_op);
            emit_store_lvalue(cs, sp->named_expr);
        }
        if (sp->number_expr >= 0) {
            uint16_t br_skip_num;
            op_lda_dp(cs, dp_op);
            br_skip_num = br_begin(cs, 0xF0);
            op_lda_dp(cs, dp_num);
            io_store_int_acc(cs, sp->number_expr, 0);
            br_end(br_skip_num);
        }
        if (sp->name_expr >= 0) {
            uint16_t br_not_op_nm, br_nm_join;
            op_lda_dp(cs, dp_op);
            br_not_op_nm = br_begin(cs, 0xF0);
            op_lda_dp(cs, dp_slt);
            op_clc(cs);
            em8(cs, 0x69); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 4u));
            op_sta_dp(cs, DP_SPTR0);
            io_store_cstr_to_char_lv(cs, sp->name_expr);
            br_nm_join = br_begin(cs, 0x80);
            br_end(br_not_op_nm);
            io_store_lit_to_char_lv(cs, sp->name_expr, "");
            br_end(br_nm_join);
        }
    } else {
        /* INQUIRE by FILE=fn */
        uint16_t jmp_found_open, jmp_probe_done;
        io_stage_filename(cs, sp->file_expr);

        /* Save staged filename into CG_STR_TMP (if NAME= requested) before SD calls */
        if (sp->name_expr >= 0) {
            uint16_t p_cp;
            em8(cs, 0xA0); em16(cs, 0x0000u);
            p_cp = g_cg.pc;
            em8(cs, 0xBB);
            em8(cs, 0xE2); em8(cs, 0x20);
            em_sd_cmd_long(cs, 0xBF, 0u);
            em8(cs, 0x99); em16(cs, CG_STR_TMP);
            em8(cs, 0xC2); em8(cs, 0x20);
            em8(cs, 0xC8);
            em8(cs, 0xC0); em16(cs, 0x0010u);
            br_back(cs, 0x90, p_cp);
        }

        /* 1. Check slot 0 in unit_tbl */
        em8(cs, 0xA0); em16(cs, 0x0000u);
        em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
        {
            uint16_t br_s0_free = br_begin(cs, 0xF0);
            em8(cs, 0x64); em8(cs, DP_T3);           /* DP_T3 = 0 */
            io_emit_cmp_cmd_to_slot(cs);
            op_lda_dp(cs, DP_T2);
            {
                uint16_t br_s0_no = br_begin(cs, 0xF0);
                op_lda_imm(cs, 0x0001u);
                op_sta_dp(cs, dp_ex);
                op_sta_dp(cs, dp_op);
                em8(cs, 0xA0); em16(cs, 0x0000u);
                em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
                em8(cs, 0x3A);                       /* unit_plus1 - 1 */
                op_sta_dp(cs, dp_num);
                jmp_found_open = cg_jmp_begin(cs);
                br_end(br_s0_no);
            }
            br_end(br_s0_free);
        }

        /* 2. Check slot 1 (Y = 20) in unit_tbl */
        {
            uint16_t jmp_found_open2 = 0;
            em8(cs, 0xA0); em16(cs, 20u);
            em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
            {
                uint16_t br_s1_free = br_begin(cs, 0xF0);
                op_lda_imm(cs, 20u);
                op_sta_dp(cs, DP_T3);
                io_emit_cmp_cmd_to_slot(cs);
                op_lda_dp(cs, DP_T2);
                {
                    uint16_t br_s1_no = br_begin(cs, 0xF0);
                    op_lda_imm(cs, 0x0001u);
                    op_sta_dp(cs, dp_ex);
                    op_sta_dp(cs, dp_op);
                    em8(cs, 0xA0); em16(cs, 20u);
                    em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
                    em8(cs, 0x3A);
                    op_sta_dp(cs, dp_num);
                    jmp_found_open2 = cg_jmp_begin(cs);
                    br_end(br_s1_no);
                }
                br_end(br_s1_free);
            }

            /* 3. Not currently open: probe existence on SD-DOS using a free FD (or borrow input FD) */
            em8(cs, 0xA0); em16(cs, 0x0000u);
            em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
            {
                uint16_t br_s0_busy = br_begin(cs, 0xD0);
                em8(cs, 0x64); em8(cs, DP_T3);       /* Free slot 0 */
                io_set_active_fd_from_t3(cs);
                op_jsl_sddos(cs, VEC_SD_OPEN_IN);
                em8(cs, 0xC2); em8(cs, 0x30);
                {
                    uint16_t br_miss0 = br_begin(cs, 0xB0);
                    op_jsl_sddos(cs, VEC_SD_CLOSE_IN);
                    em8(cs, 0xC2); em8(cs, 0x30);
                    op_lda_imm(cs, 0x0001u);
                    op_sta_dp(cs, dp_ex);
                    br_end(br_miss0);
                }
                jmp_probe_done = cg_jmp_begin(cs);

                br_end(br_s0_busy);
                em8(cs, 0xA0); em16(cs, 20u);
                em8(cs, 0xB9); em16(cs, g_cg.unit_tbl_off);
                {
                    uint16_t br_both_busy = br_begin(cs, 0xD0);
                    uint16_t jmp_done1;
                    op_lda_imm(cs, 20u);
                    op_sta_dp(cs, DP_T3);           /* Free slot 1 */
                    io_set_active_fd_from_t3(cs);
                    op_jsl_sddos(cs, VEC_SD_OPEN_IN);
                    em8(cs, 0xC2); em8(cs, 0x30);
                    {
                        uint16_t br_miss1 = br_begin(cs, 0xB0);
                        op_jsl_sddos(cs, VEC_SD_CLOSE_IN);
                        em8(cs, 0xC2); em8(cs, 0x30);
                        op_lda_imm(cs, 0x0001u);
                        op_sta_dp(cs, dp_ex);
                        br_end(br_miss1);
                    }
                    jmp_done1 = cg_jmp_begin(cs);

                    /* Both slots busy: borrow an input slot (is_out == 0) if available */
                    br_end(br_both_busy);
                    em8(cs, 0xA0); em16(cs, 0x0000u);
                    em8(cs, 0xB9); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
                    {
                        uint16_t br_s0_out = br_begin(cs, 0xD0);
                        em8(cs, 0x64); em8(cs, DP_T3);
                        {
                            uint16_t jmp_got_borrow = cg_jmp_begin(cs);
                            br_end(br_s0_out);
                            em8(cs, 0xA0); em16(cs, 20u);
                            em8(cs, 0xB9); em16(cs, (uint16_t)(g_cg.unit_tbl_off + 2u));
                            {
                                uint16_t br_s1_in = br_begin(cs, 0xF0);
                                /* Both slots are open for OUTPUT -> cannot probe safely */
                                jmp_err = cg_jmp_begin(cs);
                                br_end(br_s1_in);
                            }
                            op_lda_imm(cs, 20u);
                            op_sta_dp(cs, DP_T3);
                            cg_jmp_end(jmp_got_borrow);
                        }
                        /* Save borrowed input slot's 32-bit offset on hardware stack */
                        io_set_active_fd_from_t3(cs);
                        em8(cs, 0x64); em8(cs, DP_A32_LO);
                        em8(cs, 0x64); em8(cs, DP_A32_HI);
                        io_emit_seek_dp32(cs, 1u);   /* SEEK_CUR(0) */
                        em_sd_cmd_long(cs, 0xAF, 0u);
                        op_pha(cs);
                        em_sd_cmd_long(cs, 0xAF, 2u);
                        op_pha(cs);
                        op_jsl_sddos(cs, VEC_SD_CLOSE_IN);
                        em8(cs, 0xC2); em8(cs, 0x30);

                        /* Re-stage target filename (SEEK_CUR clobbered SD_CMD_BUF) & probe */
                        io_stage_filename(cs, sp->file_expr);
                        io_set_active_fd_from_t3(cs);
                        op_jsl_sddos(cs, VEC_SD_OPEN_IN);
                        em8(cs, 0xC2); em8(cs, 0x30);
                        {
                            uint16_t br_miss_b = br_begin(cs, 0xB0);
                            op_jsl_sddos(cs, VEC_SD_CLOSE_IN);
                            em8(cs, 0xC2); em8(cs, 0x30);
                            op_lda_imm(cs, 0x0001u);
                            op_sta_dp(cs, dp_ex);
                            br_end(br_miss_b);
                        }
                        /* Restore borrowed slot's open file & 32-bit position */
                        io_copy_slot_name(cs, 0);
                        op_jsl_sddos(cs, VEC_SD_OPEN_IN);
                        em8(cs, 0xC2); em8(cs, 0x30);
                        op_pla(cs);
                        op_sta_dp(cs, DP_A32_HI);
                        op_pla(cs);
                        op_sta_dp(cs, DP_A32_LO);
                        io_emit_seek_dp32(cs, 0u);
                    }
                    cg_jmp_end(jmp_done1);
                }
                cg_jmp_end(jmp_probe_done);
            }
            cg_jmp_end(jmp_found_open);
            if (jmp_found_open2 != 0) cg_jmp_end(jmp_found_open2);
        }

        if (sp->exist_expr >= 0) {
            op_lda_dp(cs, dp_ex);
            emit_store_lvalue(cs, sp->exist_expr);
        }
        if (sp->opened_expr >= 0) {
            op_lda_dp(cs, dp_op);
            emit_store_lvalue(cs, sp->opened_expr);
        }
        if (sp->named_expr >= 0) {
            op_lda_imm(cs, 0x0001u);
            emit_store_lvalue(cs, sp->named_expr);
        }
        if (sp->number_expr >= 0) {
            uint16_t br_skip_n;
            op_lda_dp(cs, dp_op);
            br_skip_n = br_begin(cs, 0xF0);
            op_lda_dp(cs, dp_num);
            io_store_int_acc(cs, sp->number_expr, 0);
            br_end(br_skip_n);
        }
        if (sp->name_expr >= 0) {
            op_lda_imm(cs, CG_STR_TMP);
            op_sta_dp(cs, DP_SPTR0);
            io_store_cstr_to_char_lv(cs, sp->name_expr);
        }
    }

    if (sp->access_expr >= 0) {
        io_store_lit_to_char_lv(cs, sp->access_expr, "SEQUENTIAL");
    }
    if (sp->form_expr >= 0) {
        io_store_lit_to_char_lv(cs, sp->form_expr, "FORMATTED");
    }
    if (sp->blank_expr >= 0) {
        io_store_lit_to_char_lv(cs, sp->blank_expr, "NULL");
    }

    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    if (jmp_err != 0) {
        cg_jmp_end(jmp_err);
        io_store_iostat_imm(cs, sp, 0x0001u);
        if (sp->err_label != 0) {
            cg_emit_lbl_jmp(cs, sp->err_label);
        }
    }
    cg_jmp_end(jmp_done);
}

#ifdef FORT_TARGET_FUZIX
/* Stage CHARACTER expression file_nd into CG_FUZIX_PATH_BUF (max 57 chars, trim trailing spaces, NUL) */
static void fuzix_stage_filename(CompilerState *cs, int16_t file_nd) {
    uint16_t p_loop, p_done_len, p_done_max, p_trim, p_trim_zero, p_trim_done;
    emit_char_expr(cs, file_nd);
    op_sta_dp(cs, DP_SPTR0);
    op_lda_dp(cs, DP_T0);
    op_sta_dp(cs, DP_SLEN0);

    em8(cs, 0xA0); em16(cs, 0x0000u);
    p_loop = g_cg.pc;
    em8(cs, 0x98);
    em8(cs, 0xC5); em8(cs, DP_SLEN0);
    p_done_len = br_begin(cs, 0xB0);
    em8(cs, 0xC0); em16(cs, 57u);
    p_done_max = br_begin(cs, 0xB0);
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xB1); em8(cs, DP_SPTR0);
    em8(cs, 0x99); em16(cs, CG_FUZIX_PATH_BUF);
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xC8);
    br_back(cs, 0x80, p_loop);
    br_end(p_done_len);
    br_end(p_done_max);

    p_trim = g_cg.pc;
    em8(cs, 0xC0); em16(cs, 0x0000u);
    p_trim_zero = br_begin(cs, 0xF0);
    em8(cs, 0x88);
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xB9); em16(cs, CG_FUZIX_PATH_BUF);
    em8(cs, 0xC9); em8(cs, 0x20);
    em8(cs, 0xC2); em8(cs, 0x20);
    p_trim_done = br_begin(cs, 0xD0);
    br_back(cs, 0x80, p_trim);
    br_end(p_trim_done);
    em8(cs, 0xC8);
    br_end(p_trim_zero);

    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xA9); em8(cs, 0x00);
    em8(cs, 0x99); em16(cs, CG_FUZIX_PATH_BUF);
    em8(cs, 0xC2); em8(cs, 0x30);
}

/* Copy 58 bytes between CG_FUZIX_PATH_BUF and unit_tbl[DP_T3 + 6 .. +63]. */
static void fuzix_copy_slot_name(CompilerState *cs, int to_slot) {
    uint16_t p_loop;
    op_lda_dp(cs, DP_T3);
    op_clc(cs);
    em8(cs, 0x69); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 6u));
    op_sta_dp(cs, DP_PTR);
    em8(cs, 0xA0); em16(cs, 0x0000u);
    p_loop = g_cg.pc;
    em8(cs, 0xE2); em8(cs, 0x20);
    if (to_slot) {
        em8(cs, 0xB9); em16(cs, CG_FUZIX_PATH_BUF);
        em8(cs, 0x91); em8(cs, DP_PTR);
    } else {
        em8(cs, 0xB1); em8(cs, DP_PTR);
        em8(cs, 0x99); em16(cs, CG_FUZIX_PATH_BUF);
    }
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xC8);
    em8(cs, 0xC0); em16(cs, 58u);
    br_back(cs, 0xD0, p_loop);
}

/* Invoke FUZIX open(CG_FUZIX_PATH_BUF, flags, 0644). Exit: X==0 ok (A=fd), X!=0 err. */
static void fuzix_emit_open_call(CompilerState *cs, uint16_t flags) {
    em8(cs, 0xF4); em16(cs, 0x01A4u);           /* PEA #0644 (mode) */
    em8(cs, 0xA2); em16(cs, CG_FUZIX_PATH_BUF); /* LDX #path */
    em8(cs, 0xA0); em16(cs, flags);             /* LDY #flags */
    op_lda_imm(cs, FUZIX_SYS_OPEN);
    em8(cs, 0x00); em8(cs, 0x00);               /* BRK #$00 */
    em8(cs, 0x7A);                              /* PLY (pop mode) */
    em8(cs, 0xC2); em8(cs, 0x30);               /* REP #$30 */
}

/* Invoke FUZIX _lseek(unit_tbl[DP_T3].fd, CG_FUZIX_SEEK_OFF, whence). Exit: C=0 ok, C=1 err. */
static void fuzix_emit_lseek(CompilerState *cs, uint16_t whence) {
    uint16_t br_ok, br_done;
    em8(cs, 0xA4); em8(cs, DP_T3);              /* LDY dp:T3 */
    em8(cs, 0xBE); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 2u)); /* LDX tbl+2,Y (fd) */
    em8(cs, 0xF4); em16(cs, whence);            /* PEA #whence */
    em8(cs, 0xA0); em16(cs, CG_FUZIX_SEEK_OFF); /* LDY #&offset */
    op_lda_imm(cs, FUZIX_SYS_LSEEK);
    em8(cs, 0x00); em8(cs, 0x00);               /* BRK #$00 */
    em8(cs, 0x7A);                              /* PLY (pop whence) */
    em8(cs, 0xC2); em8(cs, 0x30);               /* REP #$30 */
    em8(cs, 0xE0); em16(cs, 0x0000u);           /* CPX #0 */
    br_ok = br_begin(cs, 0xF0);
    em8(cs, 0x38);                              /* SEC */
    br_done = br_begin(cs, 0x80);
    br_end(br_ok);
    em8(cs, 0x18);                              /* CLC */
    br_end(br_done);
}

/* Read 1 byte from unit_tbl[DP_T3].fd into A (0x0000..0x00FF). */
static void fuzix_emit_read_1byte_fd(CompilerState *cs) {
    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0xBE); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 2u));
    em8(cs, 0xF4); em16(cs, 0x0001u);
    em8(cs, 0xA0); em16(cs, CG_FUZIX_IO_CH);
    op_lda_imm(cs, FUZIX_SYS_READ);
    em8(cs, 0x00); em8(cs, 0x00);
    em8(cs, 0x7A);
    em8(cs, 0xC2); em8(cs, 0x30);
    op_lda_abs(cs, CG_FUZIX_IO_CH);
    em8(cs, 0x29); em16(cs, 0x00FFu);
}

/* Compare CG_FUZIX_PATH_BUF against unit_tbl[DP_T3 + 6]. Sets DP_T2 = 1 on match, 0 else. */
static void fuzix_emit_cmp_path_to_slot(CompilerState *cs) {
    uint16_t p_loop, br_mismatch, br_match, br_done;
    op_lda_dp(cs, DP_T3);
    op_clc(cs);
    em8(cs, 0x69); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 6u));
    op_sta_dp(cs, DP_PTR);
    em8(cs, 0x64); em8(cs, DP_T2);
    em8(cs, 0xA0); em16(cs, 0x0000u);
    p_loop = g_cg.pc;
    em8(cs, 0xE2); em8(cs, 0x20);
    em8(cs, 0xB9); em16(cs, CG_FUZIX_PATH_BUF);
    em8(cs, 0xD1); em8(cs, DP_PTR);             /* CMP (dp:PTR),Y */
    br_mismatch = br_begin(cs, 0xD0);
    em8(cs, 0xC9); em8(cs, 0x00);
    br_match = br_begin(cs, 0xF0);
    em8(cs, 0xC2); em8(cs, 0x20);
    em8(cs, 0xC8);
    em8(cs, 0xC0); em16(cs, 58u);
    br_back(cs, 0x90, p_loop);
    br_done = br_begin(cs, 0x80);

    br_end(br_match);
    em8(cs, 0xC2); em8(cs, 0x20);
    op_lda_imm(cs, 0x0001u);
    op_sta_dp(cs, DP_T2);
    {
        uint16_t br_done2 = br_begin(cs, 0x80);
        br_end(br_mismatch);
        em8(cs, 0xC2); em8(cs, 0x20);
        br_end(br_done);
        br_end(br_done2);
    }
    em8(cs, 0xC2); em8(cs, 0x30);
}

static void fuzix_emit_nd_open(CompilerState *cs, const IoSpec *sp) {
    uint16_t jmp_err_full, jmp_err_open, jmp_done;
    fuzix_stage_filename(cs, sp->file_expr);
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_jsr(cs, g_cg.rt_io_flush_to_in);

    /* If DP_T3 == 0xFFFF (full) -> error */
    op_lda_dp(cs, DP_T3);
    em8(cs, 0xC9); em16(cs, 0xFFFFu);
    {
        uint16_t br_has_slot = br_begin(cs, 0xD0);
        jmp_err_full = cg_jmp_begin(cs);
        br_end(br_has_slot);
    }

    /* If unit was already open (slot.unit_plus1 != 0), close old fd first */
    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0xB9); em16(cs, CG_FUZIX_UNIT_TBL);
    {
        uint16_t br_free = br_begin(cs, 0xF0);
        em8(cs, 0xBE); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 2u));
        op_lda_imm(cs, FUZIX_SYS_CLOSE);
        em8(cs, 0x00); em8(cs, 0x00);
        em8(cs, 0xC2); em8(cs, 0x30);
        em8(cs, 0xA4); em8(cs, DP_T3);
        op_lda_imm(cs, 0x0000u);
        em8(cs, 0x99); em16(cs, CG_FUZIX_UNIT_TBL);
        br_end(br_free);
    }

    op_lda_dp(cs, DP_T0);
    op_pha(cs);
    em8(cs, 0x64); em8(cs, DP_LAST_CR);

    if (sp->status_expr >= 0 && cs->nodes[sp->status_expr].kind == ND_STR &&
        (cg_char_lit_eq(cs, sp->status_expr, "NEW") ||
         cg_char_lit_eq(cs, sp->status_expr, "REPLACE"))) {
        fuzix_emit_open_call(cs, (uint16_t)(FUZIX_O_RDWR | FUZIX_O_CREAT | FUZIX_O_TRUNC));
        em8(cs, 0xE0); em16(cs, 0x0000u);
        {
            uint16_t br_ok = br_begin(cs, 0xF0);
            op_pla(cs);
            jmp_err_open = cg_jmp_begin(cs);
            br_end(br_ok);
        }
    } else if (sp->status_expr >= 0 && cs->nodes[sp->status_expr].kind == ND_STR &&
               cg_char_lit_eq(cs, sp->status_expr, "OLD")) {
        uint16_t br_ok1;
        fuzix_emit_open_call(cs, FUZIX_O_RDWR);
        em8(cs, 0xE0); em16(cs, 0x0000u);
        br_ok1 = br_begin(cs, 0xF0);
        fuzix_emit_open_call(cs, FUZIX_O_RDONLY);
        em8(cs, 0xE0); em16(cs, 0x0000u);
        {
            uint16_t br_ok2 = br_begin(cs, 0xF0);
            op_pla(cs);
            jmp_err_open = cg_jmp_begin(cs);
            br_end(br_ok2);
        }
        br_end(br_ok1);
    } else {
        uint16_t br_ok1;
        fuzix_emit_open_call(cs, (uint16_t)(FUZIX_O_RDWR | FUZIX_O_CREAT));
        em8(cs, 0xE0); em16(cs, 0x0000u);
        br_ok1 = br_begin(cs, 0xF0);
        fuzix_emit_open_call(cs, FUZIX_O_RDONLY);
        em8(cs, 0xE0); em16(cs, 0x0000u);
        {
            uint16_t br_ok2 = br_begin(cs, 0xF0);
            op_pla(cs);
            jmp_err_open = cg_jmp_begin(cs);
            br_end(br_ok2);
        }
        br_end(br_ok1);
    }

    /* A = opened fd; store fd and unit_plus1 into slot DP_T3 */
    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0x99); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 2u));
    op_pla(cs);
    em8(cs, 0x99); em16(cs, CG_FUZIX_UNIT_TBL);
    fuzix_copy_slot_name(cs, 1);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_err_full);
    cg_jmp_end(jmp_err_open);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) cg_emit_lbl_jmp(cs, sp->err_label);
    cg_jmp_end(jmp_done);
}

static void fuzix_emit_nd_close(CompilerState *cs, const IoSpec *sp) {
    uint16_t jmp_not_open, jmp_err, jmp_done;
    int is_delete = (sp->status_expr >= 0 && cs->nodes[sp->status_expr].kind == ND_STR &&
                     cg_char_lit_eq(cs, sp->status_expr, "DELETE"));

    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_jsr(cs, g_cg.rt_io_flush_to_in);
    {
        uint16_t br_found = br_begin(cs, 0x90);
        jmp_not_open = cg_jmp_begin(cs);
        br_end(br_found);
    }
    em8(cs, 0x64); em8(cs, DP_LAST_CR);
    em8(cs, 0xA4); em8(cs, DP_T3);
    em8(cs, 0xBE); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 2u));
    op_lda_imm(cs, FUZIX_SYS_CLOSE);
    em8(cs, 0x00); em8(cs, 0x00);
    em8(cs, 0xC2); em8(cs, 0x30);
    em8(cs, 0xE0); em16(cs, 0x0000u);
    {
        uint16_t br_ok = br_begin(cs, 0xF0);
        jmp_err = cg_jmp_begin(cs);
        br_end(br_ok);
    }
    if (is_delete) {
        fuzix_copy_slot_name(cs, 0);
        em8(cs, 0xA2); em16(cs, CG_FUZIX_PATH_BUF);
        op_lda_imm(cs, FUZIX_SYS_UNLINK);
        em8(cs, 0x00); em8(cs, 0x00);
        em8(cs, 0xC2); em8(cs, 0x30);
    }
    em8(cs, 0xA4); em8(cs, DP_T3);
    op_lda_imm(cs, 0x0000u);
    em8(cs, 0x99); em16(cs, CG_FUZIX_UNIT_TBL);

    cg_jmp_end(jmp_not_open);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_err);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) cg_emit_lbl_jmp(cs, sp->err_label);
    cg_jmp_end(jmp_done);
}

static void fuzix_emit_nd_rewind(CompilerState *cs, const IoSpec *sp) {
    uint16_t jmp_neg1, jmp_neg2, jmp_not_open, jmp_io_err, jmp_done;
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_lda_dp(cs, DP_T0);
    { uint16_t b = br_begin(cs, 0xD0); jmp_neg1 = cg_jmp_begin(cs); br_end(b); }
    { uint16_t b = br_begin(cs, 0x10); jmp_neg2 = cg_jmp_begin(cs); br_end(b); }
    op_jsr(cs, g_cg.rt_io_flush_to_in);
    { uint16_t b = br_begin(cs, 0x90); jmp_not_open = cg_jmp_begin(cs); br_end(b); }
    em8(cs, 0x64); em8(cs, DP_LAST_CR);
    em8(cs, 0x9C); em16(cs, CG_FUZIX_SEEK_OFF);
    em8(cs, 0x9C); em16(cs, (uint16_t)(CG_FUZIX_SEEK_OFF + 2u));
    fuzix_emit_lseek(cs, 0u);
    { uint16_t b = br_begin(cs, 0x90); jmp_io_err = cg_jmp_begin(cs); br_end(b); }

    cg_jmp_end(jmp_not_open);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_neg1);
    cg_jmp_end(jmp_neg2);
    cg_jmp_end(jmp_io_err);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) cg_emit_lbl_jmp(cs, sp->err_label);
    cg_jmp_end(jmp_done);
}

static void fuzix_emit_nd_endfile(CompilerState *cs, const IoSpec *sp) {
    uint16_t jmp_err1, jmp_err2, jmp_err3, jmp_err4, jmp_done;
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_lda_dp(cs, DP_T0);
    { uint16_t b = br_begin(cs, 0xD0); jmp_err1 = cg_jmp_begin(cs); br_end(b); }
    { uint16_t b = br_begin(cs, 0x10); jmp_err2 = cg_jmp_begin(cs); br_end(b); }
    op_jsr(cs, g_cg.rt_io_flush_to_in);
    { uint16_t b = br_begin(cs, 0x90); jmp_err3 = cg_jmp_begin(cs); br_end(b); }
    em8(cs, 0x64); em8(cs, DP_LAST_CR);
    em8(cs, 0x9C); em16(cs, CG_FUZIX_SEEK_OFF);
    em8(cs, 0x9C); em16(cs, (uint16_t)(CG_FUZIX_SEEK_OFF + 2u));
    fuzix_emit_lseek(cs, 2u);
    { uint16_t b = br_begin(cs, 0x90); jmp_err4 = cg_jmp_begin(cs); br_end(b); }
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_err1);
    cg_jmp_end(jmp_err2);
    cg_jmp_end(jmp_err3);
    cg_jmp_end(jmp_err4);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) cg_emit_lbl_jmp(cs, sp->err_label);
    cg_jmp_end(jmp_done);
}

static void fuzix_emit_seek_dp32(CompilerState *cs, uint16_t whence) {
    op_lda_dp(cs, DP_A32_LO); op_sta_abs(cs, CG_FUZIX_SEEK_OFF);
    op_lda_dp(cs, DP_A32_HI); op_sta_abs(cs, (uint16_t)(CG_FUZIX_SEEK_OFF + 2u));
    fuzix_emit_lseek(cs, whence);
}

static void fuzix_emit_nd_backspace(CompilerState *cs, const IoSpec *sp) {
    uint16_t jmp_err1, jmp_err2, jmp_err3, jmp_err4, jmp_bof_ok, jmp_done;
    uint16_t p_scan_loop;
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_lda_dp(cs, DP_T0);
    { uint16_t b = br_begin(cs, 0xD0); jmp_err1 = cg_jmp_begin(cs); br_end(b); }
    { uint16_t b = br_begin(cs, 0x10); jmp_err2 = cg_jmp_begin(cs); br_end(b); }
    op_jsr(cs, g_cg.rt_io_flush_to_in);
    { uint16_t b = br_begin(cs, 0x90); jmp_err3 = cg_jmp_begin(cs); br_end(b); }
    em8(cs, 0x64); em8(cs, DP_LAST_CR);

    em8(cs, 0x64); em8(cs, DP_A32_LO);
    em8(cs, 0x64); em8(cs, DP_A32_HI);
    fuzix_emit_seek_dp32(cs, 1u);               /* SEEK_CUR(0) */
    { uint16_t b = br_begin(cs, 0x90); jmp_err4 = cg_jmp_begin(cs); br_end(b); }

    op_lda_abs(cs, CG_FUZIX_SEEK_OFF); op_sta_dp(cs, DP_A32_LO);
    op_lda_abs(cs, (uint16_t)(CG_FUZIX_SEEK_OFF + 2u)); op_sta_dp(cs, DP_A32_HI);

    op_lda_dp(cs, DP_A32_LO); em8(cs, 0x05); em8(cs, DP_A32_HI);
    { uint16_t b = br_begin(cs, 0xD0); jmp_bof_ok = cg_jmp_begin(cs); br_end(b); }

    io_emit_dec_dp32(cs);
    fuzix_emit_seek_dp32(cs, 0u);
    fuzix_emit_read_1byte_fd(cs);
    em8(cs, 0xC9); em16(cs, 0x000Au);           /* LF? */
    {
        uint16_t br_not_lf = br_begin(cs, 0xD0);
        op_lda_dp(cs, DP_A32_LO); em8(cs, 0x05); em8(cs, DP_A32_HI);
        {
            uint16_t br_zero = br_begin(cs, 0xF0);
            io_emit_dec_dp32(cs);
            fuzix_emit_seek_dp32(cs, 0u);
            fuzix_emit_read_1byte_fd(cs);
            em8(cs, 0xC9); em16(cs, 0x000Du);   /* CR? */
            {
                uint16_t br_cr = br_begin(cs, 0xF0);
                em8(cs, 0xE6); em8(cs, DP_A32_LO);
                { uint16_t bnc = br_begin(cs, 0xD0); em8(cs, 0xE6); em8(cs, DP_A32_HI); br_end(bnc); }
                br_end(br_cr);
            }
            br_end(br_zero);
        }
        br_end(br_not_lf);
    }

    p_scan_loop = g_cg.pc;
    op_lda_dp(cs, DP_A32_LO); em8(cs, 0x05); em8(cs, DP_A32_HI);
    {
        uint16_t br_gt0 = br_begin(cs, 0xD0);
        uint16_t jmp_bof_done;
        fuzix_emit_seek_dp32(cs, 0u);
        jmp_bof_done = cg_jmp_begin(cs);

        br_end(br_gt0);
        io_emit_dec_dp32(cs);
        fuzix_emit_seek_dp32(cs, 0u);
        fuzix_emit_read_1byte_fd(cs);
        em8(cs, 0xC9); em16(cs, 0x000Au);
        {
            uint16_t b_lf = br_begin(cs, 0xF0);
            em8(cs, 0xC9); em16(cs, 0x000Du);
            {
                uint16_t b_cr = br_begin(cs, 0xF0);
                op_jmp(cs, p_scan_loop);
                br_end(b_cr);
            }
            br_end(b_lf);
        }
        em8(cs, 0xE6); em8(cs, DP_A32_LO);
        { uint16_t bnc2 = br_begin(cs, 0xD0); em8(cs, 0xE6); em8(cs, DP_A32_HI); br_end(bnc2); }
        fuzix_emit_seek_dp32(cs, 0u);
        cg_jmp_end(jmp_bof_done);
    }

    cg_jmp_end(jmp_bof_ok);
    io_store_iostat_imm(cs, sp, 0x0000u);
    jmp_done = cg_jmp_begin(cs);

    cg_jmp_end(jmp_err1);
    cg_jmp_end(jmp_err2);
    cg_jmp_end(jmp_err3);
    cg_jmp_end(jmp_err4);
    io_store_iostat_imm(cs, sp, 0x0001u);
    if (sp->err_label != 0) cg_emit_lbl_jmp(cs, sp->err_label);
    cg_jmp_end(jmp_done);
}

static void fuzix_emit_nd_inquire(CompilerState *cs, const IoSpec *sp) {
    const uint8_t dp_ex  = DP_C32_LO;
    const uint8_t dp_op  = DP_C32_HI;
    const uint8_t dp_num = DP_D32_LO;
    const uint8_t dp_slt = DP_D32_HI;

    em8(cs, 0x64); em8(cs, dp_ex);
    em8(cs, 0x64); em8(cs, dp_op);
    em8(cs, 0x64); em8(cs, dp_num);
    em8(cs, 0x64); em8(cs, dp_slt);

    if (sp->unit_expr >= 0) {
        uint16_t jmp_neg_done = 0;
        if (cs->nodes[sp->unit_expr].type == TY_INT32) {
            emit_expr32(cs, sp->unit_expr, TY_INT32);
            op_lda_dp(cs, DP_A32_HI);
            { uint16_t b = br_begin(cs, 0x10); jmp_neg_done = cg_jmp_begin(cs); br_end(b); }
            op_lda_dp(cs, DP_A32_LO);
        } else {
            emit_expr(cs, sp->unit_expr);
            { uint16_t b = br_begin(cs, 0x10); jmp_neg_done = cg_jmp_begin(cs); br_end(b); }
        }
        op_sta_dp(cs, dp_num);
        em8(cs, 0x1A);
        op_sta_dp(cs, DP_T0);
        op_lda_imm(cs, 0x0001u);
        op_sta_dp(cs, dp_ex);
        op_jsr(cs, g_cg.rt_io_flush_to_in);
        {
            uint16_t br_nc = br_begin(cs, 0xB0);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, dp_op);
            op_lda_dp(cs, DP_T3);
            op_sta_dp(cs, dp_slt);
            br_end(br_nc);
        }
        cg_jmp_end(jmp_neg_done);

        if (sp->exist_expr >= 0)  { op_lda_dp(cs, dp_ex); emit_store_lvalue(cs, sp->exist_expr); }
        if (sp->opened_expr >= 0) { op_lda_dp(cs, dp_op); emit_store_lvalue(cs, sp->opened_expr); }
        if (sp->named_expr >= 0)  { op_lda_dp(cs, dp_op); emit_store_lvalue(cs, sp->named_expr); }
        if (sp->number_expr >= 0) {
            op_lda_dp(cs, dp_op);
            {
                uint16_t bsk = br_begin(cs, 0xF0);
                op_lda_dp(cs, dp_num);
                io_store_int_acc(cs, sp->number_expr, 0);
                br_end(bsk);
            }
        }
        if (sp->name_expr >= 0) {
            uint16_t br_no, jmp_j;
            op_lda_dp(cs, dp_op);
            br_no = br_begin(cs, 0xF0);
            op_lda_dp(cs, dp_slt);
            op_clc(cs);
            em8(cs, 0x69); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 6u));
            op_sta_dp(cs, DP_SPTR0);
            io_store_cstr_to_char_lv(cs, sp->name_expr);
            jmp_j = cg_jmp_begin(cs);
            br_end(br_no);
            io_store_lit_to_char_lv(cs, sp->name_expr, "");
            cg_jmp_end(jmp_j);
        }
    } else {
        uint16_t p_loop, jmp_found_open, jmp_probe_done;
        fuzix_stage_filename(cs, sp->file_expr);

        if (sp->name_expr >= 0) {
            uint16_t p_cp;
            em8(cs, 0xA0); em16(cs, 0x0000u);
            p_cp = g_cg.pc;
            em8(cs, 0xE2); em8(cs, 0x20);
            em8(cs, 0xB9); em16(cs, CG_FUZIX_PATH_BUF);
            em8(cs, 0x99); em16(cs, CG_FUZIX_STR_TMP);
            em8(cs, 0xC2); em8(cs, 0x20);
            em8(cs, 0xC8);
            em8(cs, 0xC0); em16(cs, 58u);
            br_back(cs, 0x90, p_cp);
        }

        /* Scan 8 slots in CG_FUZIX_UNIT_TBL */
        em8(cs, 0x64); em8(cs, DP_T3);
        p_loop = g_cg.pc;
        em8(cs, 0xA4); em8(cs, DP_T3);
        em8(cs, 0xB9); em16(cs, CG_FUZIX_UNIT_TBL);
        {
            uint16_t br_free = br_begin(cs, 0xF0);
            fuzix_emit_cmp_path_to_slot(cs);
            op_lda_dp(cs, DP_T2);
            {
                uint16_t br_no = br_begin(cs, 0xF0);
                op_lda_imm(cs, 0x0001u);
                op_sta_dp(cs, dp_ex);
                op_sta_dp(cs, dp_op);
                em8(cs, 0xA4); em8(cs, DP_T3);
                em8(cs, 0xB9); em16(cs, CG_FUZIX_UNIT_TBL);
                em8(cs, 0x3A);
                op_sta_dp(cs, dp_num);
                jmp_found_open = cg_jmp_begin(cs);
                br_end(br_no);
            }
            br_end(br_free);
        }
        op_lda_dp(cs, DP_T3);
        op_clc(cs);
        em8(cs, 0x69); em16(cs, CG_FUZIX_UNIT_SZ);
        op_sta_dp(cs, DP_T3);
        em8(cs, 0xC9); em16(cs, CG_FUZIX_UNIT_SZ * CG_FUZIX_UNIT_SLOTS);
        br_back(cs, 0x90, p_loop);

        /* Not open: probe existence via open(path, O_RDONLY) + close(fd) */
        fuzix_emit_open_call(cs, FUZIX_O_RDONLY);
        em8(cs, 0xE0); em16(cs, 0x0000u);
        {
            uint16_t br_miss = br_begin(cs, 0xD0);
            em8(cs, 0xAA);                      /* TAX (fd) */
            op_lda_imm(cs, FUZIX_SYS_CLOSE);
            em8(cs, 0x00); em8(cs, 0x00);
            em8(cs, 0xC2); em8(cs, 0x30);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, dp_ex);
            br_end(br_miss);
        }
        jmp_probe_done = cg_jmp_begin(cs);
        cg_jmp_end(jmp_found_open);
        cg_jmp_end(jmp_probe_done);

        if (sp->exist_expr >= 0)  { op_lda_dp(cs, dp_ex); emit_store_lvalue(cs, sp->exist_expr); }
        if (sp->opened_expr >= 0) { op_lda_dp(cs, dp_op); emit_store_lvalue(cs, sp->opened_expr); }
        if (sp->named_expr >= 0)  { op_lda_imm(cs, 0x0001u); emit_store_lvalue(cs, sp->named_expr); }
        if (sp->number_expr >= 0) {
            op_lda_dp(cs, dp_op);
            {
                uint16_t bsk = br_begin(cs, 0xF0);
                op_lda_dp(cs, dp_num);
                io_store_int_acc(cs, sp->number_expr, 0);
                br_end(bsk);
            }
        }
        if (sp->name_expr >= 0) {
            op_lda_imm(cs, CG_FUZIX_STR_TMP);
            op_sta_dp(cs, DP_SPTR0);
            io_store_cstr_to_char_lv(cs, sp->name_expr);
        }
    }

    if (sp->access_expr >= 0) io_store_lit_to_char_lv(cs, sp->access_expr, "SEQUENTIAL");
    if (sp->form_expr >= 0)   io_store_lit_to_char_lv(cs, sp->form_expr, "FORMATTED");
    if (sp->blank_expr >= 0)  io_store_lit_to_char_lv(cs, sp->blank_expr, "NULL");
    io_store_iostat_imm(cs, sp, 0x0000u);
}

static void fuzix_emit_select_unit(CompilerState *cs, const IoSpec *sp, int is_read) {
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    op_jsr(cs, g_cg.rt_io_flush_to_in);
    {
        uint16_t br_miss = br_begin(cs, 0xB0);
        uint16_t br_done;
        em8(cs, 0xA4); em8(cs, DP_T3);
        em8(cs, 0xB9); em16(cs, (uint16_t)(CG_FUZIX_UNIT_TBL + 2u));
        op_sta_abs(cs, CG_FUZIX_CUR_FD);
        op_lda_imm(cs, 0x0001u);
        op_sta_dp(cs, DP_IO_MODE);
        br_done = br_begin(cs, 0x80);

        br_end(br_miss);
        op_lda_dp(cs, DP_T0);
        em8(cs, 0xC9); em16(cs, (uint16_t)(is_read ? 6u : 7u));
        {
            uint16_t br_bad = br_begin(cs, 0xD0);
            uint16_t br_okc;
            em8(cs, 0x64); em8(cs, DP_IO_MODE);
            br_okc = br_begin(cs, 0x80);
            br_end(br_bad);
            op_lda_imm(cs, 0x0001u);
            op_sta_dp(cs, DP_IO_ERR);
            br_end(br_okc);
        }
        br_end(br_done);
    }
}
#endif /* FORT_TARGET_FUZIX */

static void io_emit_select_unit(CompilerState *cs, const IoSpec *sp, int is_read) {
    em8(cs, 0x64); em8(cs, DP_IO_EOF);
    em8(cs, 0x64); em8(cs, DP_IO_ERR);

    if (sp->unit_expr < 0) {
        em8(cs, 0x64); em8(cs, DP_IO_MODE); /* Console '*' */
        return;
    }

    if (cs->nodes[sp->unit_expr].type == TY_CHAR) {
        emit_char_expr(cs, sp->unit_expr);
        op_sta_dp(cs, DP_IF_PTR);
        op_lda_dp(cs, DP_T0);
        op_sta_dp(cs, DP_IF_LEN);
        em8(cs, 0x64); em8(cs, DP_IF_POS);
        em8(cs, 0x64); em8(cs, DP_OUT_MAX);
        em8(cs, 0x64); em8(cs, DP_LAST_CR);
        if (!is_read) {
            op_jsr_base(cs, RT_ID_IF_CLEAR);
        }
        op_lda_imm(cs, 0x0003);
        op_sta_dp(cs, DP_IO_MODE);
        return;
    }

#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) { fuzix_emit_select_unit(cs, sp, is_read); return; }
#endif
    io_emit_unit_plus1_to_t0(cs, sp->unit_expr);
    io_emit_lookup_unit(cs);
    {
        uint16_t br_miss = br_begin(cs, 0xB0); /* BCS not_open */
        uint16_t br_s1, br_sjoin, br_done;
        op_lda_dp(cs, DP_T3);
        br_s1 = br_begin(cs, 0xD0);            /* BNE slot1 */
        op_lda_imm(cs, 0x0001);                /* mode 1 = SD slot 0 */
        br_sjoin = br_begin(cs, 0x80);
        br_end(br_s1);
        op_lda_imm(cs, 0x0002);                /* mode 2 = SD slot 1 */
        br_end(br_sjoin);
        op_sta_dp(cs, DP_IO_MODE);
        br_done = br_begin(cs, 0x80);

        br_end(br_miss);
        /* Allow default console unit 5 (READ) or unit 6 (WRITE) -> unit_num+1 == 6 or 7 */
        op_lda_dp(cs, DP_T0);
        em8(cs, 0xC9); em16(cs, (uint16_t)(is_read ? 6u : 7u));
        {
            uint16_t br_bad = br_begin(cs, 0xD0);
            uint16_t br_okc;
            em8(cs, 0x64); em8(cs, DP_IO_MODE);
            br_okc = br_begin(cs, 0x80);
            br_end(br_bad);
            op_lda_imm(cs, 0x0001);
            op_sta_dp(cs, DP_IO_ERR);
            br_end(br_okc);
        }
        br_end(br_done);
    }
}

static void io_emit_finish_rw(CompilerState *cs, const IoSpec *sp, int is_read) {
    uint16_t jmp_done_err, jmp_done_eof = 0;
    /* Always restore DP_IO_MODE = 0 (console UART) */
    em8(cs, 0x64); em8(cs, DP_IO_MODE);

    /* 1. Check DP_IO_ERR */
    op_lda_dp(cs, DP_IO_ERR);
    {
        uint16_t br_no_err = br_begin(cs, 0xF0);
        io_store_iostat_imm(cs, sp, 0x0001u);
        if (sp->err_label != 0) {
            cg_emit_lbl_jmp(cs, sp->err_label);
        }
        jmp_done_err = cg_jmp_begin(cs);
        br_end(br_no_err);
    }

    /* 2. Check DP_IO_EOF (READ only; negative IOSTAT=-1 per F77 12.6) */
    if (is_read) {
        op_lda_dp(cs, DP_IO_EOF);
        {
            uint16_t br_no_eof = br_begin(cs, 0xF0);
            io_store_iostat_imm(cs, sp, 0xFFFFu);
            if (sp->end_label != 0) {
                cg_emit_lbl_jmp(cs, sp->end_label);
            }
            jmp_done_eof = cg_jmp_begin(cs);
            br_end(br_no_eof);
        }
    }

    /* 3. Normal completion: IOSTAT = 0 */
    io_store_iostat_imm(cs, sp, 0x0000u);
    cg_jmp_end(jmp_done_err);
    if (is_read) cg_jmp_end(jmp_done_eof);
}


static void emit_stmt(CompilerState *cs, int16_t nd_idx) {
    const AstNode *nd = &cs->nodes[nd_idx];

    switch (nd->kind) {
    case ND_ASSIGN:
        if (is_num32_type(cs->nodes[nd->a].type)) {
            emit_expr32(cs, nd->b, cs->nodes[nd->a].type);
            emit_store_lvalue32(cs, nd->a);
            break;
        }
        if (cs->nodes[nd->a].type == TY_INT16 && is_num32_type(cs->nodes[nd->b].type)) {
            emit_expr32(cs, nd->b, cs->nodes[nd->b].type);
            emit_convert_num(cs, cs->nodes[nd->b].type, TY_INT16);
            emit_store_lvalue(cs, nd->a);
            break;
        }
        if (nd->type == TY_CHAR) {
            emit_char_expr(cs, nd->a);
            op_pha(cs);
            op_lda_dp(cs, DP_T0);
            op_pha(cs);
            emit_char_expr(cs, nd->b);
            op_sta_dp(cs, DP_SPTR1);
            op_lda_dp(cs, DP_T0);
            op_sta_dp(cs, DP_SLEN1);
            op_pla(cs);
            op_sta_dp(cs, DP_SLEN0);
            op_pla(cs);
            op_sta_dp(cs, DP_SPTR0);
            op_jsr_base(cs, RT_ID_STR_COPY);
            break;
        }
        emit_expr(cs, nd->b);
        emit_store_lvalue(cs, nd->a);
        break;

    case ND_GOTO: {
        int16_t lidx = lbl_get_or_add(cs, (uint32_t)nd->ival);
        em8(cs, 0x4C);
        if (cs->fixup_count < FN_MAX_FIXUPS) {
            cs->fixups[cs->fixup_count].patch_off = g_cg.pc;
            cs->fixups[cs->fixup_count].target_idx = (uint16_t)lidx;
            cs->fixups[cs->fixup_count].fixup_kind = FIX_LABEL_ABS16;
            cs->fixup_count++;
        }
        em16(cs, 0);
        break;
    }

    case ND_IF_LOGICAL: {
        uint16_t skip_patch;
        emit_expr(cs, nd->a);
        skip_patch = emit_jmp_if_zero(cs);
        emit_stmt(cs, nd->b);
        patch16(skip_patch, g_cg.pc);
        break;
    }

    case ND_IF_BLOCK: {
        IfPatchFrame *f = &g_cg.if_stack[g_cg.if_depth++];
        f->end_count = 0;
        emit_expr(cs, nd->a);
        f->false_patch = emit_jmp_if_zero(cs);
        break;
    }

    case ND_ELSEIF: {
        IfPatchFrame *f = &g_cg.if_stack[g_cg.if_depth - 1];
        em8(cs, 0x4C);
        if (f->end_count < 8) f->end_patches[f->end_count++] = g_cg.pc;
        em16(cs, 0);
        patch16(f->false_patch, g_cg.pc);
        emit_expr(cs, nd->a);
        f->false_patch = emit_jmp_if_zero(cs);
        break;
    }

    case ND_ELSE: {
        IfPatchFrame *f = &g_cg.if_stack[g_cg.if_depth - 1];
        em8(cs, 0x4C);
        if (f->end_count < 8) f->end_patches[f->end_count++] = g_cg.pc;
        em16(cs, 0);
        patch16(f->false_patch, g_cg.pc);
        f->false_patch = 0;
        break;
    }

    case ND_ENDIF: {
        IfPatchFrame *f = &g_cg.if_stack[--g_cg.if_depth];
        uint8_t i;
        if (f->false_patch) {
            patch16(f->false_patch, g_cg.pc);
        }
        for (i = 0; i < f->end_count; i++) {
            patch16(f->end_patches[i], g_cg.pc);
        }
        break;
    }

    case ND_DO: {
        DoPatchFrame *df = &g_cg.do_stack[g_cg.do_depth++];
        uint16_t b_neg, b_cmp;
        df->target_label = (uint32_t)nd->ival;
        df->var_sym = nd->op;
        df->limit_addr = alloc_data(cs, 2);
        df->step_addr  = alloc_data(cs, 2);

        emit_expr(cs, nd->a);
        emit_store_sym(cs, df->var_sym);
        emit_expr(cs, nd->b);
        op_sta_abs(cs, df->limit_addr);
        if (nd->c >= 0) {
            emit_expr(cs, nd->c);
        } else {
            op_lda_imm(cs, 1);
        }
        op_sta_abs(cs, df->step_addr);

        df->loop_top = g_cg.pc;
        op_lda_abs(cs, df->step_addr);
        b_neg = br_begin(cs, 0x30);     /* BMI negative_step */
        emit_load_sym(cs, df->var_sym);
        op_sta_dp(cs, DP_T1);
        op_lda_abs(cs, df->limit_addr);
        op_sta_dp(cs, DP_T0);
        b_cmp = br_begin(cs, 0x80);     /* BRA do_cmp */
        br_end(b_neg);
        op_lda_abs(cs, df->limit_addr);
        op_sta_dp(cs, DP_T1);
        emit_load_sym(cs, df->var_sym);
        op_sta_dp(cs, DP_T0);
        br_end(b_cmp);
        emit_relop(cs, TOK_LE);
        df->exit_patch = emit_jmp_if_zero(cs);
        break;
    }

    case ND_CALL_STMT:
        emit_call_args_and_jsr(cs, nd->a, nd->b);
        break;

    case ND_OPEN:
        cg_emit_nd_open(cs, nd);
        break;

    case ND_CLOSE:
        cg_emit_nd_close(cs, nd);
        break;

    case ND_REWIND:
        cg_emit_nd_rewind(cs, nd);
        break;

    case ND_BACKSPACE:
        cg_emit_nd_backspace(cs, nd);
        break;

    case ND_ENDFILE:
        cg_emit_nd_endfile(cs, nd);
        break;

    case ND_INQUIRE:
        cg_emit_nd_inquire(cs, nd);
        break;

    case ND_PRINT: {
        const IoSpec *rw_sp = (nd->op & IO_OP_SPEC_BIT) ? &cs->io_specs[nd->b] : NULL;
        int16_t eff_op = rw_sp ? (int16_t)rw_sp->fmt_op : nd->op;
        int16_t eff_b  = rw_sp ? rw_sp->fmt_b : nd->b;
        int16_t item = nd->a;
        uint16_t jmp_skip = 0;

        if (rw_sp) {
            uint16_t br_ok;
            io_emit_select_unit(cs, rw_sp, 0);
            op_lda_dp(cs, DP_IO_ERR);
            br_ok = br_begin(cs, 0xF0);
            jmp_skip = cg_jmp_begin(cs);
            br_end(br_ok);
        }

        if (eff_op == 2) {
            emit_formatted_write(cs, eff_b, item, nd->line);
        } else {
            while (item >= 0) {
                const AstNode *it = &cs->nodes[item];
                if (it->type == TY_CHAR) {
                    emit_char_expr(cs, item);
                    op_sta_dp(cs, DP_SPTR0);
                    op_lda_dp(cs, DP_T0);
                    op_sta_dp(cs, DP_SLEN0);
                    op_jsr_base(cs, RT_ID_PRINT_CHARS);
                } else if (it->type == TY_LOGICAL16) {
                    emit_expr(cs, item);
                    op_jsr(cs, g_cg.rt_print_bool);
                } else if (it->type == TY_INT32) {
                    emit_expr32(cs, item, TY_INT32);
                    op_jsr_n32(cs, N32_ID_PRINT_I32);
                } else if (it->type == TY_REAL32) {
                    emit_expr32(cs, item, TY_REAL32);
                    op_lda_imm(cs, 0);
                    op_sta_dp(cs, DP_FWID);
                    op_lda_imm(cs, 4);
                    op_sta_dp(cs, DP_FDEC);
                    op_jsr_n32(cs, N32_ID_PRINT_F32_W);
                } else {
                    emit_expr(cs, item);
                    op_jsr(cs, g_cg.rt_print_i16);
                }
                item = it->c;
            }
            op_jsr(cs, g_cg.rt_print_nl);
        }

        if (rw_sp) {
            cg_jmp_end(jmp_skip);
            io_emit_finish_rw(cs, rw_sp, 0);
        }
        break;
    }

    case ND_READ: {
        const IoSpec *rw_sp = (nd->op & IO_OP_SPEC_BIT) ? &cs->io_specs[nd->b] : NULL;
        int16_t eff_op = rw_sp ? (int16_t)rw_sp->fmt_op : nd->op;
        int16_t eff_b  = rw_sp ? rw_sp->fmt_b : nd->b;
        int16_t item = nd->a;
        uint16_t jmp_skip = 0;

        if (rw_sp) {
            uint16_t br_ok;
            io_emit_select_unit(cs, rw_sp, 1);
            op_lda_dp(cs, DP_IO_ERR);
            br_ok = br_begin(cs, 0xF0);
            jmp_skip = cg_jmp_begin(cs);
            br_end(br_ok);
        }

        if (eff_op == 2) {
            emit_formatted_read(cs, eff_b, item, nd->line);
        } else {
            while (item >= 0) {
                if (cs->nodes[item].type == TY_CHAR) {
                    emit_char_expr(cs, item);
                    op_sta_dp(cs, DP_SPTR0);
                    op_lda_dp(cs, DP_T0);
                    op_sta_dp(cs, DP_SLEN0);
                    op_jsr_base(cs, RT_ID_READ_CHARS);
                } else if (cs->nodes[item].type == TY_INT32) {
                    op_jsr_n32(cs, N32_ID_READ_I32);
                    if (rw_sp) {
                        uint16_t br_eof;
                        op_lda_dp(cs, DP_IO_EOF);
                        br_eof = br_begin(cs, 0xD0);
                        emit_store_lvalue32(cs, item);
                        br_end(br_eof);
                    } else {
                        emit_store_lvalue32(cs, item);
                    }
                } else if (cs->nodes[item].type == TY_REAL32) {
                    op_jsr_n32(cs, N32_ID_READ_F32);
                    if (rw_sp) {
                        uint16_t br_eof;
                        op_lda_dp(cs, DP_IO_EOF);
                        br_eof = br_begin(cs, 0xD0);
                        emit_store_lvalue32(cs, item);
                        br_end(br_eof);
                    } else {
                        emit_store_lvalue32(cs, item);
                    }
                } else {
                    op_jsr(cs, g_cg.rt_read_i16);
                    if (rw_sp) {
                        uint16_t br_eof;
                        op_pha(cs);
                        op_lda_dp(cs, DP_IO_EOF);
                        br_eof = br_begin(cs, 0xD0);
                        op_pla(cs);
                        emit_store_lvalue(cs, item);
                        {
                            uint16_t br_sk = br_begin(cs, 0x80);
                            br_end(br_eof);
                            op_pla(cs);
                            br_end(br_sk);
                        }
                    } else {
                        emit_store_lvalue(cs, item);
                    }
                }
                item = cs->nodes[item].c;
            }
        }

        if (rw_sp) {
            cg_jmp_end(jmp_skip);
            io_emit_finish_rw(cs, rw_sp, 1);
        }
        break;
    }

    case ND_RETURN:
        if (cs->unit_kind == GLOB_FUNC) {
            int16_t ridx = sym_find(cs, cs->unit_name);
            if (ridx >= 0) {
                if (cs->syms[ridx].type == TY_CHAR) {
                    op_lda_imm(cs, cs->syms[ridx].addr_or_off);
                } else if (is_num32_type(cs->syms[ridx].type)) {
                    emit_load_sym32(cs, ridx);
                } else {
                    op_lda_abs(cs, cs->syms[ridx].addr_or_off);
                }
            }
        }
        op_rts(cs);
        break;

    case ND_STOP:
        op_jmp(cs, g_cg.rt_exit);
        break;

    case ND_CONTINUE:
        break;

    default:
        break;
    }
}

int cg_emit_unit(CompilerState *cs) {
    GlobalSym *g = &cs->globals[cs->unit_global_idx];
    uint16_t i;

    if (g->arity > 0 && g->param_base == 0) {
        g->param_base = alloc_data(cs, (uint16_t)(g->arity * 2u));
        g->char_len_base = alloc_data(cs, (uint16_t)(g->arity * 2u));
    }

    for (i = 0; i < cs->sym_count; i++) {
        Symbol *sym = &cs->syms[i];
        if (sym->sclass == SC_DUMMY) {
            sym->addr_or_off = (uint16_t)(g->param_base + sym->addr_or_off * 2u);
        } else if (sym->sclass == SC_LOCAL || sym->sclass == SC_RETVAL) {
            uint32_t elems = 1;
            uint8_t d;
            for (d = 0; d < sym->ndim; d++) {
                elems *= (uint32_t)((int32_t)sym->dims[d].hi - (int32_t)sym->dims[d].lo + 1);
            }
            sym->addr_or_off = alloc_data(cs, (uint16_t)((elems * sym->elem_size + 1u) & ~1u));
        }
    }
    if (cs->diag_kind != DIAG_NONE) return 0;

    /* Commit unit DATA initializers to persistent program table */
    for (i = 0; i < cs->unit_data_count; i++) {
        const UnitDataItem *ud = &cs->unit_data[i];
        const Symbol *sym = &cs->syms[ud->sym_idx];
        uint16_t elem_bytes = (uint16_t)(ud->elem_idx * sym->elem_size);
        if (ud->val_type == TY_CHAR) {
            const char *src_s = fn_pool_str(cs, ud->str_off);
            int16_t tid = (sym->sclass == SC_COMMON) ? (int16_t)(-(sym->common_idx + 1)) : 0;
            uint16_t boff = (uint16_t)(sym->addr_or_off + elem_bytes);
            if (!char_data_record(cs, tid, boff, sym->elem_size, ud->count,
                                  src_s, (uint16_t)strlen(src_s), ud->line)) {
                return 0;
            }
        } else if (ud->val_type == TY_INT32 || ud->val_type == TY_REAL32) {
            int16_t tid = (sym->sclass == SC_COMMON) ? (int16_t)(-(sym->common_idx + 1)) : 0;
            uint16_t base = (uint16_t)(sym->addr_or_off + elem_bytes);
            uint16_t r;
            for (r = 0; r < ud->count; r++) {
                uint16_t eb = (uint16_t)(base + r * 4u);
                if (!data_record_span(cs, tid, eb, 1u, (uint16_t)(ud->val32 & 0xFFFFu), ud->line) ||
                    !data_record_span(cs, tid, (uint16_t)(eb + 2u), 1u, (uint16_t)(ud->val32 >> 16), ud->line)) {
                    return 0;
                }
            }
        } else if (sym->sclass == SC_COMMON) {
            int16_t tid = (int16_t)(-(sym->common_idx + 1));
            uint16_t boff = (uint16_t)(sym->addr_or_off + elem_bytes);
            if (!data_record_span(cs, tid, boff, ud->count, ud->val, ud->line)) return 0;
        } else {
            /* target_id = 0 marks fixed Bank $02 static address */
            uint16_t abs_addr = (uint16_t)(sym->addr_or_off + elem_bytes);
            if (!data_record_span(cs, 0, abs_addr, ud->count, ud->val, ud->line)) return 0;
        }
    }

    if (cs->unit_kind == GLOB_BLOCKDATA) {
        g->resolved_addr = g_cg.pc;
        return 1;
    }

    g->resolved_addr = g_cg.pc;
    g_cg.if_depth = 0;
    g_cg.do_depth = 0;

    for (i = 0; i < cs->stmt_count; i++) {
        uint32_t lbl = cs->stmts[i].label;
        if (lbl != 0) {
            int16_t lidx = lbl_get_or_add(cs, lbl);
            if (lidx >= 0) {
                cs->labels[lidx].code_off = g_cg.pc;
            }
        }
        emit_stmt(cs, cs->stmts[i].node);
        if (cs->diag_kind != DIAG_NONE) return 0;

        while (lbl != 0 && g_cg.do_depth > 0 &&
               g_cg.do_stack[g_cg.do_depth - 1].target_label == lbl) {
            DoPatchFrame *df = &g_cg.do_stack[--g_cg.do_depth];
            op_clc(cs);
            emit_load_sym(cs, df->var_sym);
            em8(cs, 0x6D); em16(cs, df->step_addr); /* ADC step_addr */
            emit_store_sym(cs, df->var_sym);
            op_jmp(cs, df->loop_top);
            patch16(df->exit_patch, g_cg.pc);
        }
    }

    if (cs->unit_kind == GLOB_FUNC) {
        int16_t ridx = sym_find(cs, cs->unit_name);
        if (ridx >= 0) {
            if (cs->syms[ridx].type == TY_CHAR) {
                op_lda_imm(cs, cs->syms[ridx].addr_or_off);
            } else {
                op_lda_abs(cs, cs->syms[ridx].addr_or_off);
            }
        }
    }
    op_rts(cs);

    for (i = 0; i < cs->fixup_count; i++) {
        Fixup *fx = &cs->fixups[i];
        if (fx->fixup_kind == FIX_LABEL_ABS16) {
            patch16(fx->patch_off, cs->labels[fx->target_idx].code_off);
        }
    }
    return 1;
}

int cg_finalize_and_write(CompilerState *cs, const char *out_path) {
    uint16_t i;
    uint16_t main_addr = 0;
    uint16_t data_init_addr;
    uint16_t bss_len;

    /* 1. Allocate final Bank $02 addresses for all COMMON blocks using their max_size */
    for (i = 0; i < cs->common_count; i++) {
        uint16_t sz = (uint16_t)((cs->commons[i].max_size + 1u) & ~1u);
        cs->commons[i].base_addr = alloc_data(cs, sz);
        if (cs->diag_kind != DIAG_NONE) return 0;
    }

    /* 2. Patch all COMMON instruction operands (base_addr + member byte_off) */
    for (i = 0; i < g_cg.common_fixup_count; i++) {
        const CommonFixup *cf = &g_cg.common_fixups[i];
        uint16_t resolved = (uint16_t)(cs->commons[cf->common_idx].base_addr + cf->byte_off);
        patch16(cf->patch_off, resolved);
    }

    /* 3. Emit persistent CHARACTER DATA pool & __data_init subroutine */
    {
        uint16_t cpool_base = g_cg.pc;
        for (i = 0; i < cs->char_init_pool_used; i++) {
            em8(cs, (uint8_t)cs->char_init_pool[i]);
        }
        data_init_addr = g_cg.pc;
        for (i = 0; i < cs->char_init_count; i++) {
            const CharDataInit *ci = &cs->char_inits[i];
            uint16_t addr = (ci->target_id < 0)
                            ? (uint16_t)(cs->commons[-ci->target_id - 1].base_addr + ci->byte_off)
                            : ci->byte_off;
            uint16_t r;
            for (r = 0; r < ci->repeat_count; r++) {
                op_lda_imm(cs, (uint16_t)(cpool_base + ci->cpool_off));
                op_sta_dp(cs, DP_SPTR1);
                op_lda_imm(cs, ci->src_len);
                op_sta_dp(cs, DP_SLEN1);
                op_lda_imm(cs, (uint16_t)(addr + r * ci->elem_len));
                op_sta_dp(cs, DP_SPTR0);
                op_lda_imm(cs, ci->elem_len);
                op_sta_dp(cs, DP_SLEN0);
                op_jsr_base(cs, RT_ID_STR_COPY);
            }
        }
    }
    for (i = 0; i < cs->data_init_count; i++) {
        const DataInit *di = &cs->data_inits[i];
        uint16_t addr;
        if (di->val == 0 || di->count == 0) {
            /* Already zeroed by the startup STZ $8000,X loop */
            continue;
        }
        if (di->target_id < 0) {
            uint16_t cidx = (uint16_t)(-di->target_id - 1);
            addr = (uint16_t)(cs->commons[cidx].base_addr + di->byte_off);
        } else {
            addr = di->byte_off;
        }

        op_lda_imm(cs, di->val);
        if (di->count == 1) {
            op_sta_abs(cs, addr);
        } else if (di->count == 2) {
            op_sta_abs(cs, addr);
            op_sta_abs(cs, (uint16_t)(addr + 2u));
        } else {
            uint16_t loop_pc;
            em8(cs, 0xA2); em16(cs, (uint16_t)((di->count - 1u) * 2u)); /* LDX #(count-1)*2 */
            loop_pc = g_cg.pc;
            em8(cs, 0x9D); em16(cs, addr);                               /* STA addr,X       */
            em8(cs, 0xCA); em8(cs, 0xCA);                               /* DEX ; DEX        */
            br_back(cs, 0x10, loop_pc);                                  /* BPL loop_pc      */
        }
    }
    op_rts(cs);
    if (cs->diag_kind != DIAG_NONE) return 0;

    bss_len = (uint16_t)((g_cg.data_ptr - (CG_IS_FUZIX(cs) ? CG_FUZIX_DATA_BASE : CG_DATA_BASE) + 1u) & ~1u);

    for (i = 0; i < cs->global_count; i++) {
        if (cs->globals[i].kind == GLOB_MAIN) {
            main_addr = (uint16_t)cs->globals[i].resolved_addr;
            break;
        }
    }
    patch16(g_cg.data_init_jsr_patch, data_init_addr);
    patch16(g_cg.main_jsr_patch, main_addr);
    patch16(g_cg.bss_len_patch, bss_len);

    for (i = 0; i < g_cg.call_fixup_count; i++) {
        CallFixup *cf = &g_cg.call_fixups[i];
        patch16(cf->patch_off, (uint16_t)cs->globals[cf->glob_idx].resolved_addr);
    }

    /* Propagate num32 dependencies on char_ops / fmt_io before emitting */
    {
        uint16_t nm = g_cg.num32.used_mask;
        if (nm & (N32_F32_PRINT | N32_INT_IO)) {
            g_cg.base_rt_mask |= RT_BASE_CHAR_OPS;
        }
        if (nm & (N32_F32_READ | N32_INT_IO)) {
            g_cg.base_rt_mask |= RT_BASE_FMT_IO;
        }
        if (g_cg.base_rt_mask & RT_BASE_FMT_IO) {
            g_cg.base_rt_mask |= RT_BASE_CHAR_OPS;
        }
    }
    if (g_cg.base_rt_mask & RT_BASE_CHAR_OPS) cg_init_char_ops(cs);
    if (g_cg.base_rt_mask & RT_BASE_FMT_IO)   cg_init_fmt_io(cs);
    if (cs->diag_kind != DIAG_NONE) return 0;

    g_cg.num32.rt_print_spaces = g_cg.rt_print_spaces;
    g_cg.num32.rt_line_getc    = g_cg.rt_line_getc;

    /* Emit only the 32-bit/FP/transcendental runtime routines actually used */
    cg_num32_emit_runtime(cs, &g_cg.num32);
    if (cs->diag_kind != DIAG_NONE) return 0;

    for (i = 0; i < g_cg.base_fixup_count; i++) {
        uint16_t addr = base_rt_resolve_addr(g_cg.base_fixups[i].rt_id);
        patch16(g_cg.base_fixups[i].patch_off, addr);
    }
    for (i = 0; i < g_cg.n32_fixup_count; i++) {
        uint16_t addr = n32_resolve_addr(g_cg.n32_fixups[i].rt_id);
        patch16(g_cg.n32_fixups[i].patch_off, addr);
    }

#ifdef FORT_TARGET_FUZIX
    if (CG_IS_FUZIX(cs)) {
        return fuzix_write_file(cs, out_path,
                                g_cg.code + CG_FUZIX_CODE_BASE,
                                (uint32_t)(g_cg.pc - CG_FUZIX_CODE_BASE));
    }
#endif
    return pgz_write_file(cs, out_path, 0x020000u, g_cg.code, g_cg.pc, 0x020000u);
}
