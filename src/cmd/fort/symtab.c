#include "forneo.h"
#include <stdarg.h>
#include <string.h>

void fn_init(CompilerState *cs) {
    memset(cs, 0, sizeof(*cs));
    cs->unit_global_idx = -1;
}

void fn_reset_unit(CompilerState *cs) {
    /* Preserve current statement tokens & str_pool (needed while parsing unit header) */
    cs->sym_count = 0;
    cs->label_count = 0;
    cs->fixup_count = 0;
    cs->node_count = 0;
    cs->stmt_count = 0;
    cs->ctrl_depth = 0;
    cs->in_unit = 0;
    cs->in_exec_part = 0;
    cs->unit_kind = 0;
    cs->unit_name[0] = '\0';
    cs->unit_global_idx = -1;
    cs->unit_static_bytes = 0;
    cs->unit_stmt_count = 0;
    cs->unit_common_seq = 0;
    cs->unit_data_count = 0;
    cs->format_count = 0;
    cs->io_spec_count = 0;
    cs->fmt_bc_used = 0;
    {
        uint16_t ci;
        for (ci = 0; ci < cs->common_count; ci++) {
            cs->commons[ci].unit_cursor = 0;
        }
    }
}

void fn_error(CompilerState *cs, DiagKind kind, uint16_t line, const char *fmt, ...) {
    va_list ap;
    if (cs->diag_kind != DIAG_NONE) {
        return;
    }
    cs->diag_kind = kind;
    cs->diag_line = line;
    va_start(ap, fmt);
    vsnprintf(cs->diag_msg, sizeof(cs->diag_msg), fmt, ap);
    va_end(ap);
}

const char *fn_diag_name(DiagKind kind) {
    switch (kind) {
    case DIAG_NONE:        return "OK";
    case DIAG_SYNTAX:      return "SYNTAX";
    case DIAG_SEMA:        return "SEMANTIC";
    case DIAG_UNSUPPORTED: return "UNSUPPORTED";
    case DIAG_LIMIT:       return "LIMIT";
    case DIAG_IO:          return "IO";
    default:               return "ERROR";
    }
}

const char *fn_type_name(FnType t) {
    switch (t) {
    case TY_VOID:      return "VOID";
    case TY_INT16:     return "INTEGER*2";
    case TY_INT32:     return "INTEGER*4";
    case TY_REAL32:    return "REAL*4";
    case TY_LOGICAL16: return "LOGICAL";
    case TY_CHAR:      return "CHARACTER";
    default:           return "?";
    }
}

const char *fn_fmt_i32(int32_t v) {
    static char bufs[4][16];
    static uint8_t slot = 0;
    char tmp[12];
    int n = 0, i = 0;
    uint32_t u;
    char *out = bufs[slot++ & 3u];

    if (v < 0) {
        out[i++] = '-';
        u = (uint32_t)(-(v + 1)) + 1u;
    } else {
        u = (uint32_t)v;
    }
    do {
        tmp[n++] = (char)('0' + (u % 10u));
        u /= 10u;
    } while (u > 0u);
    while (n > 0) {
        out[i++] = tmp[--n];
    }
    out[i] = '\0';
    return out;
}

uint16_t fn_pool_add(CompilerState *cs, const char *s, uint16_t len) {
    uint16_t off = cs->str_pool_used;
    if ((uint32_t)off + (uint32_t)len + 1u > FN_STR_POOL_SZ) {
        fn_error(cs, DIAG_LIMIT, 0, "String/identifier pool full (%u bytes)", FN_STR_POOL_SZ);
        return 0;
    }
    memcpy(&cs->str_pool[off], s, len);
    cs->str_pool[off + len] = '\0';
    cs->str_pool_used = (uint16_t)(off + len + 1u);
    return off;
}

const char *fn_pool_str(const CompilerState *cs, uint16_t off) {
    if (off >= cs->str_pool_used) {
        return "";
    }
    return &cs->str_pool[off];
}

FnType sym_implicit_type(const CompilerState *cs, const char *name) {
    char c = name[0];
    (void)cs;
    if (c >= 'I' && c <= 'N') {
        return TY_INT16;
    }
    return TY_REAL32;
}

uint16_t sym_type_size(FnType t) {
    switch (t) {
    case TY_INT16:
    case TY_LOGICAL16:
        return 2;
    case TY_INT32:
    case TY_REAL32:
        return 4;
    case TY_CHAR:
        return 1;
    default:
        return 2;
    }
}

int16_t sym_find(const CompilerState *cs, const char *name) {
    uint16_t i;
    for (i = 0; i < cs->sym_count; i++) {
        if (strcmp(fn_pool_str(cs, cs->syms[i].name_off), name) == 0) {
            return (int16_t)i;
        }
    }
    return -1;
}

int16_t sym_declare(CompilerState *cs, const char *name, FnType type,
                    StorageClass sc, uint8_t explicit_type, uint16_t line) {
    int16_t idx = sym_find(cs, name);
    Symbol *sym;

    if (idx >= 0) {
        sym = &cs->syms[idx];
        /* Allow typing an intrinsic/dummy/retval/unknown symbol once */
        if (explicit_type) {
            if (sym->explicit_type && sym->sclass != SC_INTRINSIC) {
                fn_error(cs, DIAG_SEMA, line, "Duplicate type declaration for '%s'", name);
                return -1;
            }
            sym->type = type;
            sym->elem_size = sym_type_size(type);
            sym->explicit_type = 1;
        }
        if (sc != SC_UNKNOWN) {
            if (sym->sclass == SC_UNKNOWN || (sym->sclass == SC_LOCAL && sc == SC_COMMON)) {
                sym->sclass = sc;
            } else if (sc == SC_EXTERNAL && sym->sclass == SC_INTRINSIC) {
                /* F77 EXTERNAL overrides built-in intrinsic of same name */
                sym->sclass = SC_EXTERNAL;
            } else if (sym->sclass != sc && !(sym->sclass == SC_DUMMY && sc == SC_LOCAL) &&
                       !(sym->sclass == SC_RETVAL && sc == SC_LOCAL) &&
                       !(sym->sclass == SC_COMMON && sc == SC_LOCAL) &&
                       !(sym->sclass == SC_LOCAL && sc == SC_COMMON)) {
                /* Note: SC_LOCAL -> SC_COMMON transition handled below */
                fn_error(cs, DIAG_SEMA, line, "Conflicting storage class for '%s'", name);
                return -1;
            }
        }
        return idx;
    }

    if (cs->sym_count >= FN_MAX_SYMS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many symbols in unit (max %u)", FN_MAX_SYMS);
        return -1;
    }

    idx = (int16_t)cs->sym_count++;
    sym = &cs->syms[idx];
    memset(sym, 0, sizeof(*sym));
    sym->name_off = fn_pool_add(cs, name, (uint16_t)strlen(name));
    sym->type = type;
    sym->sclass = sc;
    sym->elem_size = sym_type_size(type);
    sym->char_len = (type == TY_CHAR) ? 1u : 0u;
    sym->explicit_type = explicit_type;
    sym->common_idx = -1;
    return idx;
}

int16_t sym_resolve_var(CompilerState *cs, const char *name, uint16_t line) {
    int16_t idx = sym_find(cs, name);
    FnType imp;

    if (idx >= 0) {
        Symbol *sym = &cs->syms[idx];
        if (sym->sclass == SC_UNKNOWN) {
            sym->sclass = SC_LOCAL;
        } else if (sym->sclass == SC_INTRINSIC) {
            if (sym->explicit_intrinsic) {
                fn_error(cs, DIAG_SEMA, line,
                         "INTRINSIC '%s' cannot be used as a variable", name);
                return -1;
            }
            sym->sclass = SC_LOCAL;
            if (!sym->explicit_type) {
                sym->type = sym_implicit_type(cs, name);
                sym->elem_size = sym_type_size(sym->type);
                sym->char_len = (sym->type == TY_CHAR) ? 1u : 0u;
            }
        }
        /* Phase 4: REAL*4 enabled by default */
        sym->used = 1;
        return idx;
    }

    imp = sym_implicit_type(cs, name);
    idx = sym_declare(cs, name, imp, SC_LOCAL, 0, line);
    if (idx >= 0) {
        cs->syms[idx].used = 1;
    }
    return idx;
}

void sym_register_intrinsics(CompilerState *cs) {
    static const struct {
        const char *name;
        FnType      ret;
        IntrinsicId id;
    } k_intr[] = {
        { "IABS",  TY_INT16, INTR_IABS  },
        { "MOD",   TY_INT16, INTR_MOD   },
        { "MIN0",  TY_INT16, INTR_MIN0  },
        { "MAX0",  TY_INT16, INTR_MAX0  },
        { "ISIGN", TY_INT16, INTR_ISIGN },
        { "IDIM",  TY_INT16, INTR_IDIM  },
        { "INT",   TY_INT16, INTR_INT   },
        { "LEN",   TY_INT16, INTR_LEN   },
        { "INDEX", TY_INT16, INTR_INDEX },
        { "CHAR",  TY_CHAR,  INTR_CHAR  },
        { "ICHAR", TY_INT16, INTR_ICHAR },
        { "REAL",  TY_REAL32, INTR_REAL },
        { "FLOAT", TY_REAL32, INTR_FLOAT},
        { "IFIX",  TY_INT16, INTR_IFIX  },
        { "ABS",   TY_REAL32, INTR_ABS  },
        { "AMOD",  TY_REAL32, INTR_AMOD },
        { "SQRT",   TY_REAL32, INTR_SQRT  },
        { "SIN",    TY_REAL32, INTR_SIN   },
        { "COS",    TY_REAL32, INTR_COS   },
        { "TAN",    TY_REAL32, INTR_TAN   },
        { "EXP",    TY_REAL32, INTR_EXP   },
        { "LOG",    TY_REAL32, INTR_LOG   },
        { "ALOG",   TY_REAL32, INTR_LOG   },
        { "LOG10",  TY_REAL32, INTR_LOG10 },
        { "ALOG10", TY_REAL32, INTR_LOG10 },
        { "ATAN",   TY_REAL32, INTR_ATAN  },
        { "ATAN2",  TY_REAL32, INTR_ATAN2 },
        { "NINT",  TY_INT16,  INTR_NINT },
        { "SIGN",  TY_REAL32, INTR_SIGN },
        { "DIM",   TY_REAL32, INTR_DIM  },
        { "MIN",   TY_REAL32, INTR_MIN  },
        { "MAX",   TY_REAL32, INTR_MAX  },
        { "AMIN1", TY_REAL32, INTR_AMIN1},
        { "AMAX1", TY_REAL32, INTR_AMAX1}
    };
    uint16_t i;
    for (i = 0; i < (uint16_t)(sizeof(k_intr) / sizeof(k_intr[0])); i++) {
        int16_t sidx = sym_declare(cs, k_intr[i].name, k_intr[i].ret, SC_INTRINSIC, 0, 0);
        if (sidx >= 0) {
            cs->syms[sidx].addr_or_off = (uint16_t)k_intr[i].id;
        }
    }
}

int16_t glob_find(const CompilerState *cs, const char *name) {
    uint16_t i;
    for (i = 0; i < cs->global_count; i++) {
        if (strcmp(cs->globals[i].name, name) == 0) {
            return (int16_t)i;
        }
    }
    return -1;
}

int16_t glob_get_or_add(CompilerState *cs, const char *name, GlobalKind kind, uint16_t line) {
    int16_t idx = glob_find(cs, name);
    GlobalSym *g;

    if (name[0] != '\0' && common_find(cs, name) >= 0) {
        fn_error(cs, DIAG_SEMA, line,
                 "Program unit '%s' conflicts with named COMMON block", name);
        return -1;
    }
    if (idx >= 0) {
        g = &cs->globals[idx];
        if (g->kind != kind) {
            fn_error(cs, DIAG_SEMA, line,
                     "Global '%s' used as both SUBROUTINE and FUNCTION/PROGRAM", name);
            return -1;
        }
        return idx;
    }

    if (cs->global_count >= FN_MAX_GLOBALS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many global procedures (max %u)", FN_MAX_GLOBALS);
        return -1;
    }
    idx = (int16_t)cs->global_count++;
    g = &cs->globals[idx];
    memset(g, 0, sizeof(*g));
    strncpy(g->name, name, 6);
    g->name[6] = '\0';
    g->kind = kind;
    g->first_ref_line = line;
    return idx;
}

int16_t lbl_get_or_add(CompilerState *cs, uint32_t label_num) {
    uint16_t i;
    LabelEntry *le;
    for (i = 0; i < cs->label_count; i++) {
        if (cs->labels[i].label_num == label_num) {
            return (int16_t)i;
        }
    }
    if (cs->label_count >= FN_MAX_LABELS) {
        fn_error(cs, DIAG_LIMIT, 0, "Too many labels in unit (max %u)", FN_MAX_LABELS);
        return -1;
    }
    i = cs->label_count++;
    le = &cs->labels[i];
    memset(le, 0, sizeof(*le));
    le->label_num = label_num;
    return (int16_t)i;
}

int lbl_define(CompilerState *cs, uint32_t label_num, uint16_t line) {
    int16_t idx = lbl_get_or_add(cs, label_num);
    if (idx < 0) return 0;
    if (cs->labels[idx].defined) {
        fn_error(cs, DIAG_SEMA, line, "Duplicate statement label %s", fn_fmt_i32((int32_t)label_num));
        return 0;
    }
    cs->labels[idx].defined = 1;
    cs->labels[idx].def_line = line;
    return 1;
}

int lbl_reference(CompilerState *cs, uint32_t label_num, uint16_t line, uint8_t exec_target) {
    int16_t idx = lbl_get_or_add(cs, label_num);
    if (idx < 0) return 0;
    if (!cs->labels[idx].referenced) {
        cs->labels[idx].referenced = 1;
        cs->labels[idx].ref_line = line;
    }
    if (exec_target) {
        cs->labels[idx].is_exec_target = 1;
    }
    return 1;
}

int16_t ast_new(CompilerState *cs, NodeKind kind, FnType type, uint16_t line) {
    int16_t idx;
    AstNode *nd;
    if (cs->node_count >= FN_MAX_NODES) {
        fn_error(cs, DIAG_LIMIT, line, "AST node table full in unit (max %u)", FN_MAX_NODES);
        return -1;
    }
    idx = (int16_t)cs->node_count++;
    nd = &cs->nodes[idx];
    memset(nd, 0, sizeof(*nd));
    nd->kind = kind;
    nd->type = type;
    nd->c = -1;
    nd->line = line;
    return idx;
}

int16_t common_find(const CompilerState *cs, const char *name) {
    uint16_t i;
    for (i = 0; i < cs->common_count; i++) {
        if (strcmp(cs->commons[i].name, name) == 0) {
            return (int16_t)i;
        }
    }
    return -1;
}

int16_t common_get_or_add(CompilerState *cs, const char *name, uint16_t line) {
    int16_t idx = common_find(cs, name);
    CommonBlock *cb;

    if (idx >= 0) {
        return idx;
    }
    if (name[0] != '\0' && glob_find(cs, name) >= 0) {
        fn_error(cs, DIAG_SEMA, line,
                 "Named COMMON block '/%s/' conflicts with global procedure/program name", name);
        return -1;
    }
    if (cs->common_count >= FN_MAX_COMMONS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many COMMON blocks (max %u)", FN_MAX_COMMONS);
        return -1;
    }
    idx = (int16_t)cs->common_count++;
    cb = &cs->commons[idx];
    memset(cb, 0, sizeof(*cb));
    strncpy(cb->name, name, 6);
    cb->name[6] = '\0';
    cb->first_line = line;
    return idx;
}

int data_record_span(CompilerState *cs, int16_t target_id, uint16_t byte_off,
                     uint16_t count, uint16_t val, uint16_t line) {
    uint32_t new_start = byte_off;
    uint32_t new_end = (uint32_t)byte_off + (uint32_t)count * 2u;
    uint16_t i;
    DataInit *di;

    if (count == 0) return 1;

    /* Check for overlapping duplicate DATA initialization on the same storage */
    for (i = 0; i < cs->data_init_count; i++) {
        const DataInit *ex = &cs->data_inits[i];
        if (ex->target_id == target_id) {
            uint32_t ex_start = ex->byte_off;
            uint32_t ex_end = (uint32_t)ex->byte_off + (uint32_t)ex->count * 2u;
            if (new_start < ex_end && ex_start < new_end) {
                fn_error(cs, DIAG_SEMA, line,
                         "Duplicate DATA initialization of overlapping storage");
                return 0;
            }
        }
    }

    /* Coalesce adjacent identical constant runs to keep table compact */
    if (cs->data_init_count > 0) {
        DataInit *prev = &cs->data_inits[cs->data_init_count - 1];
        if (prev->target_id == target_id &&
            prev->val == val &&
            (uint32_t)prev->byte_off + (uint32_t)prev->count * 2u == new_start) {
            prev->count = (uint16_t)(prev->count + count);
            return 1;
        }
    }

    if (cs->data_init_count >= FN_MAX_DATA_INITS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many DATA initializer spans (max %u)", FN_MAX_DATA_INITS);
        return 0;
    }
    di = &cs->data_inits[cs->data_init_count++];
    di->target_id = target_id;
    di->byte_off = byte_off;
    di->count = count;
    di->val = val;
    return 1;
}

int char_data_record(CompilerState *cs, int16_t target_id, uint16_t byte_off,
                     uint16_t elem_len, uint16_t repeat_count,
                     const char *src, uint16_t src_len, uint16_t line) {
    uint32_t new_start = byte_off;
    uint32_t new_end = (uint32_t)byte_off + (uint32_t)elem_len * (uint32_t)repeat_count;
    uint16_t i;
    CharDataInit *ci;

    if (repeat_count == 0 || elem_len == 0) return 1;

    for (i = 0; i < cs->char_init_count; i++) {
        const CharDataInit *ex = &cs->char_inits[i];
        if (ex->target_id == target_id) {
            uint32_t ex_start = ex->byte_off;
            uint32_t ex_end = (uint32_t)ex->byte_off + (uint32_t)ex->elem_len * (uint32_t)ex->repeat_count;
            if (new_start < ex_end && ex_start < new_end) {
                fn_error(cs, DIAG_SEMA, line, "Duplicate CHARACTER DATA initialization of overlapping storage");
                return 0;
            }
        }
    }
    for (i = 0; i < cs->data_init_count; i++) {
        const DataInit *ex = &cs->data_inits[i];
        if (ex->target_id == target_id) {
            uint32_t ex_start = ex->byte_off;
            uint32_t ex_end = (uint32_t)ex->byte_off + (uint32_t)ex->count * 2u;
            if (new_start < ex_end && ex_start < new_end) {
                fn_error(cs, DIAG_SEMA, line, "Overlapping DATA initialization");
                return 0;
            }
        }
    }

    if (cs->char_init_count >= FN_MAX_CHAR_INITS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many CHARACTER DATA initializers (max %u)", FN_MAX_CHAR_INITS);
        return 0;
    }
    if ((uint32_t)cs->char_init_pool_used + src_len > FN_CHAR_POOL_SZ) {
        fn_error(cs, DIAG_LIMIT, line, "CHARACTER DATA string pool full (%u bytes)", FN_CHAR_POOL_SZ);
        return 0;
    }

    ci = &cs->char_inits[cs->char_init_count++];
    ci->target_id = target_id;
    ci->byte_off = byte_off;
    ci->elem_len = elem_len;
    ci->repeat_count = repeat_count;
    ci->cpool_off = cs->char_init_pool_used;
    ci->src_len = src_len;
    if (src_len > 0) {
        memcpy(&cs->char_init_pool[cs->char_init_pool_used], src, src_len);
        cs->char_init_pool_used = (uint16_t)(cs->char_init_pool_used + src_len);
    }
    return 1;
}

#include <stdlib.h>

uint32_t fn_parse_real32_bits(const char *s, int neg) {
    char tmp[64];
    size_t i = 0;
    float fv;
    uint32_t bits = 0;

    if (neg && i < sizeof(tmp) - 1) {
        tmp[i++] = '-';
    }
    while (*s && i < sizeof(tmp) - 1) {
        char c = *s++;
        if (c == 'D' || c == 'd') c = 'E';
        tmp[i++] = c;
    }
    tmp[i] = '\0';
    fv = (float)strtod(tmp, NULL);
    memcpy(&bits, &fv, sizeof(bits));
    return bits;
}
