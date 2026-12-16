#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cg_num32.h"

#define MATH_ROM_BANK      0x250000UL
#define MATH_ROM_SIZE      0x4000u    /* 16 KB Flash image ($25:0000..$25:3FFF) */
#define MATH_JT_SLOTS      64u        /* 64 * 4 bytes = $0100 bytes reserved    */
#define MATH_TRAMP_BASE    0x0100u
#define MATH_TRAMP_SIZE    14u
#define MATH_CODE_BASE     0x0240u
#define MATH_OPT_BASE      0x1000u    /* $25:1000..$25:3FFF: hand-tuned asm     */
#define MATH_OPT_HDR_SIZE  32u
#define MATH_OPT_MAX_SIZE  (MATH_ROM_SIZE - MATH_OPT_BASE)

typedef struct {
    const char *sym_name;
    uint16_t    slot;
    uint16_t    target_off;
} MathEntry;

/* Minimal fn_error stub required by cg_num32.c */
void fn_error(CompilerState *cs, DiagKind kind, uint16_t line, const char *fmt, ...) {
    va_list ap;
    (void)line;
    if (cs) cs->diag_kind = kind;
    fprintf(stderr, "[build_math_rom ERROR] ");
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fprintf(stderr, "\n");
}

static uint16_t rd_le16(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static int validate_opt_vec(const char *name, uint16_t vec) {
    if (vec == 0) return 1;
    if (vec < (MATH_OPT_BASE + MATH_OPT_HDR_SIZE) || vec >= MATH_ROM_SIZE) {
        fprintf(stderr, "[build_math_rom ERROR] Invalid %s vector $%04X (expected $%04X..$%04X)\n",
                name, (unsigned)vec,
                (unsigned)(MATH_OPT_BASE + MATH_OPT_HDR_SIZE),
                (unsigned)(MATH_ROM_SIZE - 1u));
        return 0;
    }
    return 1;
}

static void emit_trampoline(uint8_t *rom, uint16_t off, uint16_t target) {
    /* Preserves caller P (M/X/D) and Direct Page while running Math ROM at DP=$1000 */
    rom[off + 0]  = 0x08;                               /* PHP             */
    rom[off + 1]  = 0xC2; rom[off + 2]  = 0x38;         /* REP #$38        */
    rom[off + 3]  = 0x0B;                               /* PHD             */
    rom[off + 4]  = 0xF4; rom[off + 5]  = 0x00; rom[off + 6] = 0x10; /* PEA $1000 */
    rom[off + 7]  = 0x2B;                               /* PLD             */
    rom[off + 8]  = 0x20;                               /* JSR target16    */
    rom[off + 9]  = (uint8_t)(target & 0xFFu);
    rom[off + 10] = (uint8_t)((target >> 8) & 0xFFu);
    rom[off + 11] = 0x2B;                               /* PLD             */
    rom[off + 12] = 0x28;                               /* PLP             */
    rom[off + 13] = 0x6B;                               /* RTL             */
}


static uint16_t emit_dual_trampoline(uint8_t *rom, uint16_t off, uint16_t sw_target,
                                     uint16_t hw_helper, uint8_t opcode) {
    rom[off+0]=0x08; rom[off+1]=0xC2; rom[off+2]=0x38; rom[off+3]=0x0B;
    rom[off+4]=0xF4; rom[off+5]=0x00; rom[off+6]=0x10; rom[off+7]=0x2B;
    rom[off+8]=0xA5; rom[off+9]=0x5F; rom[off+10]=0x29; rom[off+11]=0xFF; rom[off+12]=0x00;
    rom[off+13]=0xD0; rom[off+14]=0x05;
    rom[off+15]=0x20; rom[off+16]=(uint8_t)(sw_target&0xFFu); rom[off+17]=(uint8_t)((sw_target>>8)&0xFFu);
    rom[off+18]=0x80; rom[off+19]=0x07;
    rom[off+20]=0x78; /* SEI: keep Teensy FPU MMIO atomic under FUZIX preemption; PLP restores I */
    rom[off+21]=0xA9; rom[off+22]=opcode; rom[off+23]=0x00;
    rom[off+24]=0x20; rom[off+25]=(uint8_t)(hw_helper&0xFFu); rom[off+26]=(uint8_t)((hw_helper>>8)&0xFFu);
    rom[off+27]=0x2B; rom[off+28]=0x28; rom[off+29]=0x6B;
    return (uint16_t)(off + 30u);
}

static uint16_t emit_fpu_mode_routines(uint8_t *rom, uint16_t off,
                                       uint16_t *out_set_off, uint16_t *out_get_off) {
    *out_set_off = off;
    rom[off+0]=0x08; rom[off+1]=0xE2; rom[off+2]=0x20;
    rom[off+3]=0xC9; rom[off+4]=0x00; rom[off+5]=0xF0; rom[off+6]=0x0C;
    rom[off+7]=0xAF; rom[off+8]=0x4E; rom[off+9]=0xA8; rom[off+10]=0x00;
    rom[off+11]=0xC9; rom[off+12]=0x54; rom[off+13]=0xD0; rom[off+14]=0x04;
    rom[off+15]=0xA9; rom[off+16]=0x01; rom[off+17]=0x80; rom[off+18]=0x02;
    rom[off+19]=0xA9; rom[off+20]=0x00;
    rom[off+21]=0x8F; rom[off+22]=0x5F; rom[off+23]=0x10; rom[off+24]=0x00;
    rom[off+25]=0xC2; rom[off+26]=0x20; rom[off+27]=0x29; rom[off+28]=0xFF; rom[off+29]=0x00;
    rom[off+30]=0x28; rom[off+31]=0x6B;
    off = (uint16_t)(off + 32u);
    *out_get_off = off;
    rom[off+0]=0x08; rom[off+1]=0xC2; rom[off+2]=0x30;
    rom[off+3]=0xAF; rom[off+4]=0x5F; rom[off+5]=0x10; rom[off+6]=0x00;
    rom[off+7]=0x29; rom[off+8]=0xFF; rom[off+9]=0x00;
    rom[off+10]=0x28; rom[off+11]=0x6B;
    return (uint16_t)(off + 12u);
}

int main(int argc, char **argv) {
    const char *rom_out = "build/rom/Math_ROM.raw";
    const char *inc_out = "build/calypsi/math_syms.inc";
    const char *hdr_out = "build/calypsi/math_syms.h";
    const char *opt_bin = NULL;
    int no_opt = 0;
    int pos_idx = 0;
    int argi;

    uint8_t rom[MATH_ROM_SIZE];
    CompilerState cs;
    CgNum32RT rt;
    uint16_t pc = MATH_CODE_BASE;
    size_t opt_bytes = 0;
    int opt_hooks = 0;
    uint16_t hw_unary=0, hw_binary=0, hw_divmod=0, hw_cmp=0;
    uint16_t fpu_set_off=0, fpu_get_off=0;
    size_t i;
    FILE *fp;

    for (argi = 1; argi < argc; argi++) {
        if (strcmp(argv[argi], "--opt") == 0 && argi + 1 < argc) {
            opt_bin = argv[++argi];
        } else if (strcmp(argv[argi], "--no-opt") == 0) {
            no_opt = 1;
        } else if (argv[argi][0] == '-') {
            fprintf(stderr, "Usage: %s [--opt math_opt.bin | --no-opt] [rom_out] [inc_out] [hdr_out]\n", argv[0]);
            return 2;
        } else {
            if (pos_idx == 0) rom_out = argv[argi];
            else if (pos_idx == 1) inc_out = argv[argi];
            else if (pos_idx == 2) hdr_out = argv[argi];
            pos_idx++;
        }
    }

    memset(rom, 0xFF, sizeof(rom));
    memset(&cs, 0, sizeof(cs));
    memset(&rt, 0, sizeof(rt));

    if (opt_bin && !no_opt) {
        fp = fopen(opt_bin, "rb");
        if (!fp) {
            perror(opt_bin);
            return 1;
        }
        opt_bytes = fread(rom + MATH_OPT_BASE, 1, MATH_OPT_MAX_SIZE + 1u, fp);
        fclose(fp);
        if (opt_bytes < MATH_OPT_HDR_SIZE || opt_bytes > MATH_OPT_MAX_SIZE) {
            fprintf(stderr, "[build_math_rom ERROR] %s size %zu out of bounds [%u..%u]\n",
                    opt_bin, opt_bytes, (unsigned)MATH_OPT_HDR_SIZE, (unsigned)MATH_OPT_MAX_SIZE);
            return 1;
        }
        struct { const char *name; uint16_t off; uint16_t *dst; } hook_map[] = {
            { "opt_fadd",  0x00u, &rt.rt_fadd  },
            { "opt_fsub",  0x02u, &rt.rt_fsub  },
            { "opt_fmul",  0x04u, &rt.rt_fmul  },
            { "opt_fdiv",  0x06u, &rt.rt_fdiv  },
            { "opt_fsqrt", 0x08u, &rt.rt_fsqrt },
            { "opt_fsin",  0x0Au, &rt.rt_fsin  },
            { "opt_fcos",  0x0Cu, &rt.rt_fcos  },
            { "opt_ftan",  0x0Eu, &rt.rt_ftan  },
            { "opt_fexp",  0x10u, &rt.rt_fexp  },
            { "opt_flog",  0x12u, &rt.rt_flog  },
            { "opt_fatan", 0x14u, &rt.rt_fatan },
        };
        hw_unary=rd_le16(rom+MATH_OPT_BASE+0x16u); hw_binary=rd_le16(rom+MATH_OPT_BASE+0x18u);
        hw_divmod=rd_le16(rom+MATH_OPT_BASE+0x1Au); hw_cmp=rd_le16(rom+MATH_OPT_BASE+0x1Cu);
        if (!validate_opt_vec("teensy_unary_op",hw_unary)||!validate_opt_vec("teensy_binary_op",hw_binary)||!validate_opt_vec("teensy_divmod_op",hw_divmod)||!validate_opt_vec("teensy_cmp_op",hw_cmp)) return 1;
        for (i = 0; i < sizeof(hook_map) / sizeof(hook_map[0]); i++) {
            uint16_t vec = rd_le16(rom + MATH_OPT_BASE + hook_map[i].off);
            if (!validate_opt_vec(hook_map[i].name, vec)) {
                return 1;
            }
            *hook_map[i].dst = vec;
            if (vec) opt_hooks++;
        }
    }

    rt.code      = rom;
    rt.pc        = &pc;
    rt.code_max  = MATH_OPT_BASE;
    rt.used_mask = (uint16_t)(N32_INT_MATH | N32_F32_CORE | N32_F32_SQRT |
                              N32_F32_TRIG | N32_F32_EXP  | N32_F32_LOG  |
                              N32_F32_ATAN);

    cg_num32_emit_runtime(&cs, &rt);
    if (cs.diag_kind != DIAG_NONE) {
        return 1;
    }

    const MathEntry entries[] = {
        { "MATH_I32_NEG",     0, rt.rt_neg32_a    },
        { "MATH_I32_MUL",     1, rt.rt_mul32      },
        { "MATH_I32_DIVMOD",  2, rt.rt_divmod32   },
        { "MATH_I32_POW",     3, rt.rt_pow32      },
        { "MATH_I32_CMP",     4, rt.rt_cmp32      },
        { "MATH_I32_TO_F32",  5, rt.rt_i32_to_f32 },
        { "MATH_F32_TO_I32",  6, rt.rt_f32_to_i32 },
        { "MATH_F32_ADD",     7, rt.rt_fadd       },
        { "MATH_F32_SUB",     8, rt.rt_fsub       },
        { "MATH_F32_MUL",     9, rt.rt_fmul       },
        { "MATH_F32_DIV",    10, rt.rt_fdiv       },
        { "MATH_F32_CMP",    11, rt.rt_fcmp       },
        { "MATH_F32_SQRT",   12, rt.rt_fsqrt      },
        { "MATH_F32_POW_I",  13, rt.rt_fpow_i     },
        { "MATH_F32_SIN",    14, rt.rt_fsin       },
        { "MATH_F32_COS",    15, rt.rt_fcos       },
        { "MATH_F32_TAN",    16, rt.rt_ftan       },
        { "MATH_F32_EXP",    17, rt.rt_fexp       },
        { "MATH_F32_LOG",    18, rt.rt_flog       },
        { "MATH_F32_LOG10",  19, rt.rt_flog10     },
        { "MATH_F32_ATAN",   20, rt.rt_fatan      },
        { "MATH_F32_ATAN2",  21, rt.rt_fatan2     },
    };
    const size_t entry_count = sizeof(entries) / sizeof(entries[0]);

    /* Fill unused jump-table slots with safe RTL; NOP; NOP; NOP */
    for (i = 0; i < MATH_JT_SLOTS; i++) {
        uint16_t slot_off = (uint16_t)(i * 4u);
        rom[slot_off + 0] = 0x6B;
        rom[slot_off + 1] = 0xEA;
        rom[slot_off + 2] = 0xEA;
        rom[slot_off + 3] = 0xEA;
    }

    for (i = 0; i < entry_count; i++) {
        uint16_t slot_off = (uint16_t)(entries[i].slot * 4u), tramp_off, hw_vec = 0;
        if (entries[i].target_off < MATH_CODE_BASE) return 1;
        if (hw_unary && hw_binary && hw_divmod && hw_cmp) {
            switch (entries[i].slot) {
                case 0: case 4: hw_vec = 0; break;
                case 2: hw_vec = hw_divmod; break;
                case 11: hw_vec = hw_cmp; break;
                case 5: case 6: case 12: case 14: case 15:
                case 16: case 17: case 18: case 19: case 20: hw_vec = hw_unary; break;
                default: hw_vec = hw_binary; break;
            }
        }
        if (hw_vec) {
            if ((uint32_t)pc + 30u > MATH_OPT_BASE) return 1;
            tramp_off = pc;
            pc = emit_dual_trampoline(rom, pc, entries[i].target_off, hw_vec, (uint8_t)entries[i].slot);
        } else {
            tramp_off = (uint16_t)(MATH_TRAMP_BASE + i * MATH_TRAMP_SIZE);
            emit_trampoline(rom, tramp_off, entries[i].target_off);
        }
        rom[slot_off+0]=0x4C; rom[slot_off+1]=(uint8_t)(tramp_off&0xFFu);
        rom[slot_off+2]=(uint8_t)((tramp_off>>8)&0xFFu); rom[slot_off+3]=0x00;
    }
    if ((uint32_t)pc + 44u > MATH_OPT_BASE) return 1;
    pc = emit_fpu_mode_routines(rom, pc, &fpu_set_off, &fpu_get_off);
    rom[88]=0x4C; rom[89]=(uint8_t)(fpu_set_off&0xFFu); rom[90]=(uint8_t)((fpu_set_off>>8)&0xFFu); rom[91]=0x00;
    rom[92]=0x4C; rom[93]=(uint8_t)(fpu_get_off&0xFFu); rom[94]=(uint8_t)((fpu_get_off>>8)&0xFFu); rom[95]=0x00;

    /* Write Math_ROM.raw */
    fp = fopen(rom_out, "wb");
    if (!fp) {
        perror(rom_out);
        return 1;
    }
    if (fwrite(rom, 1, sizeof(rom), fp) != sizeof(rom)) {
        perror(rom_out);
        fclose(fp);
        return 1;
    }
    fclose(fp);

    /* Write Calypsi assembly include (math_syms.inc) */
    fp = fopen(inc_out, "w");
    if (!fp) {
        perror(inc_out);
        return 1;
    }
    fprintf(fp, "; Auto-generated by tools/build_math_rom.c — DO NOT EDIT\n");
    fprintf(fp, "; System Math Register Block ($00:1020..$00:1033)\n");
    fprintf(fp, "MATH_REG_A_LO:   .equlab 0x001020\n");
    fprintf(fp, "MATH_REG_A_HI:   .equlab 0x001022\n");
    fprintf(fp, "MATH_REG_B_LO:   .equlab 0x001024\n");
    fprintf(fp, "MATH_REG_B_HI:   .equlab 0x001026\n");
    fprintf(fp, "MATH_REG_R_LO:   .equlab 0x001028\n");
    fprintf(fp, "MATH_REG_R_HI:   .equlab 0x00102A\n");
    fprintf(fp, "MATH_REG_C_LO:   .equlab 0x00102C\n");
    fprintf(fp, "MATH_REG_C_HI:   .equlab 0x00102E\n");
    fprintf(fp, "MATH_REG_D_LO:   .equlab 0x001030\n");
    fprintf(fp, "MATH_REG_D_HI:   .equlab 0x001032\nMATH_FPU_MODE:   .equlab 0x00105F\n\n");
    fprintf(fp, "; Bank $25 Math ROM Jump Table (24-bit JSL targets)\n");
    for (i = 0; i < entry_count; i++) {
        uint32_t vec24 = MATH_ROM_BANK + (uint32_t)(entries[i].slot * 4u);
        fprintf(fp, "%s: .equlab 0x%06lX\n", entries[i].sym_name, (unsigned long)vec24);
    }
    fprintf(fp, "MATH_FPU_SET_MODE: .equlab 0x%06lX\n", (unsigned long)(MATH_ROM_BANK + 88u));
    fprintf(fp, "MATH_FPU_GET_MODE: .equlab 0x%06lX\n", (unsigned long)(MATH_ROM_BANK + 92u));
    fclose(fp);

    /* Write C header (math_syms.h) */
    fp = fopen(hdr_out, "w");
    if (!fp) {
        perror(hdr_out);
        return 1;
    }
    fprintf(fp, "/* Auto-generated by tools/build_math_rom.c — DO NOT EDIT */\n");
    fprintf(fp, "#ifndef NEO_MATH_SYMS_H\n");
    fprintf(fp, "#define NEO_MATH_SYMS_H\n\n");
    fprintf(fp, "#define MATH_ROM_BASE    0x%06lXUL\n", (unsigned long)MATH_ROM_BANK);
    fprintf(fp, "#define MATH_DP_BASE     0x1000u\n");
    fprintf(fp, "#define MATH_REG_A_ADDR  0x001020UL\n");
    fprintf(fp, "#define MATH_REG_B_ADDR  0x001024UL\n");
    fprintf(fp, "#define MATH_REG_R_ADDR  0x001028UL\n#define MATH_FPU_MODE_ADDR 0x00105FUL\n\n");
    for (i = 0; i < entry_count; i++) {
        uint32_t vec24 = MATH_ROM_BANK + (uint32_t)(entries[i].slot * 4u);
        fprintf(fp, "#define %-16s 0x%06lXUL\n", entries[i].sym_name, (unsigned long)vec24);
    }
    fprintf(fp, "#define %-16s 0x%06lXUL\n", "MATH_FPU_SET_MODE", (unsigned long)(MATH_ROM_BANK + 88u));
    fprintf(fp, "#define %-16s 0x%06lXUL\n", "MATH_FPU_GET_MODE", (unsigned long)(MATH_ROM_BANK + 92u));
    fprintf(fp, "\n#endif /* NEO_MATH_SYMS_H */\n");
    fclose(fp);

    printf("[OK] Built %s (cg_num32=%u B, opt=%zu B, hooks=%d/11, ROM=%u B, %zu vectors at $%06lX)\n",
           rom_out, (unsigned)pc, opt_bytes, opt_hooks, (unsigned)MATH_ROM_SIZE,
           entry_count, (unsigned long)MATH_ROM_BANK);
    return 0;
}
