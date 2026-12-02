#include "forneo.h"
#include <string.h>

static const Token *cur(const CompilerState *cs) {
    if (cs->tok_pos < cs->tok_count) {
        return &cs->toks[cs->tok_pos];
    }
    return &cs->toks[cs->tok_count - 1];
}

static const Token *peek(const CompilerState *cs, uint16_t ahead) {
    uint16_t idx = (uint16_t)(cs->tok_pos + ahead);
    if (idx < cs->tok_count) {
        return &cs->toks[idx];
    }
    return &cs->toks[cs->tok_count - 1];
}

static const Token *advance(CompilerState *cs) {
    const Token *t = cur(cs);
    if (cs->tok_pos < cs->tok_count) {
        cs->tok_pos++;
    }
    return t;
}

static int match(CompilerState *cs, TokenKind k) {
    if (cur(cs)->kind == k) {
        advance(cs);
        return 1;
    }
    return 0;
}

static int expect(CompilerState *cs, TokenKind k, const char *what) {
    if (cur(cs)->kind == k) {
        advance(cs);
        return 1;
    }
    fn_error(cs, DIAG_SYNTAX, cur(cs)->line, "Expected %s", what);
    return 0;
}

static int expect_eol(CompilerState *cs) {
    if (cur(cs)->kind == TOK_EOL) {
        advance(cs);
        return 1;
    }
    fn_error(cs, DIAG_SYNTAX, cur(cs)->line, "Unexpected trailing tokens at end of statement");
    return 0;
}

static int check_int16_range(CompilerState *cs, int32_t v, uint16_t line) {
    if (v < -32768L || v > 32767L) {
        fn_error(cs, DIAG_SEMA, line, "INTEGER*2 constant %s out of range (-32768..32767)", fn_fmt_i32(v));
        return 0;
    }
    return 1;
}

static int is_num_type(FnType t) {
    return t == TY_INT16 || t == TY_INT32 || t == TY_REAL32;
}

static FnType promote_num_type(FnType a, FnType b) {
    if (a == TY_REAL32 || b == TY_REAL32) return TY_REAL32;
    if (a == TY_INT32  || b == TY_INT32)  return TY_INT32;
    return TY_INT16;
}

/* Forward declarations */
static int     parse_const_expr(CompilerState *cs, int32_t *out_val);
static int16_t parse_expr(CompilerState *cs);
static int16_t parse_logical_expr(CompilerState *cs);
static int     parse_exec_stmt(CompilerState *cs, int16_t *out_root);

static int parse_type_spec(CompilerState *cs, FnType *out_type) {
    uint16_t line = cur(cs)->line;

    if (match(cs, KW_INTEGER)) {
        *out_type = TY_INT16;
        if (match(cs, TOK_STAR)) {
            if (cur(cs)->kind != TOK_INT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected byte length after INTEGER*");
                return 0;
            }
            if (cur(cs)->ival == 2) {
                advance(cs);
            } else if (cur(cs)->ival == 4) {
                advance(cs);
                *out_type = TY_INT32;
            } else {
                fn_error(cs, DIAG_SEMA, line, "Invalid INTEGER byte width %s", fn_fmt_i32(cur(cs)->ival));
                return 0;
            }
        }
        return 1;
    }
    if (match(cs, KW_LOGICAL)) {
        *out_type = TY_LOGICAL16;
        if (match(cs, TOK_STAR)) {
            if (cur(cs)->kind != TOK_INT || (cur(cs)->ival != 2 && cur(cs)->ival != 4)) {
                fn_error(cs, DIAG_SYNTAX, line, "Invalid LOGICAL* width");
                return 0;
            }
            if (cur(cs)->ival == 4) {
                fn_error(cs, DIAG_UNSUPPORTED, line, "LOGICAL*4 deferred to Phase 4");
                return 0;
            }
            advance(cs);
        }
        return 1;
    }
    if (match(cs, KW_REAL)) {
        *out_type = TY_REAL32;
        if (match(cs, TOK_STAR)) {
            if (cur(cs)->kind != TOK_INT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected byte length after REAL*");
                return 0;
            }
            if (cur(cs)->ival == 4) {
                advance(cs);
            } else {
                fn_error(cs, DIAG_UNSUPPORTED, line, "Only REAL*4 is supported (got REAL*%s)",
                         fn_fmt_i32(cur(cs)->ival));
                return 0;
            }
        }
        return 1;
    }
    if (match(cs, KW_DOUBLE)) {
        fn_error(cs, DIAG_UNSUPPORTED, line, "DOUBLE PRECISION deferred to Phase 4");
        return 0;
    }
    if (match(cs, KW_COMPLEX)) {
        fn_error(cs, DIAG_UNSUPPORTED, line, "COMPLEX not supported in FOR-NEO");
        return 0;
    }
    if (match(cs, KW_CHARACTER)) {
        *out_type = TY_CHAR;
        return 1;
    }
    return 0;
}

/* Compile-time constant integer expression evaluator (for PARAMETER and DIMENSION) */
static int parse_const_primary(CompilerState *cs, int32_t *out) {
    uint16_t line = cur(cs)->line;
    if (match(cs, TOK_PLUS)) {
        return parse_const_primary(cs, out);
    }
    if (match(cs, TOK_MINUS)) {
        int32_t sub = 0;
        if (!parse_const_primary(cs, &sub)) return 0;
        *out = -sub;
        return 1;
    }
    if (match(cs, TOK_LPAREN)) {
        if (!parse_const_expr(cs, out)) return 0;
        return expect(cs, TOK_RPAREN, "')' in constant expression");
    }
    if (cur(cs)->kind == TOK_INT) {
        *out = cur(cs)->ival;
        advance(cs);
        return 1;
    }
    if (cur(cs)->kind == TOK_IDENT) {
        const char *name = fn_pool_str(cs, cur(cs)->str_off);
        int16_t sidx = sym_find(cs, name);
        if (sidx >= 0 && cs->syms[sidx].sclass == SC_PARAM_CONST) {
            *out = cs->syms[sidx].const_val;
            advance(cs);
            return 1;
        }
        fn_error(cs, DIAG_SEMA, line, "'%s' is not a PARAMETER constant", name);
        return 0;
    }
    fn_error(cs, DIAG_SYNTAX, line, "Expected integer constant expression");
    return 0;
}

static int parse_const_term(CompilerState *cs, int32_t *out) {
    if (!parse_const_primary(cs, out)) return 0;
    while (cur(cs)->kind == TOK_STAR || cur(cs)->kind == TOK_SLASH) {
        TokenKind op = cur(cs)->kind;
        uint16_t line = cur(cs)->line;
        int32_t rhs = 0;
        advance(cs);
        if (!parse_const_primary(cs, &rhs)) return 0;
        if (op == TOK_STAR) {
            *out *= rhs;
        } else {
            if (rhs == 0) {
                fn_error(cs, DIAG_SEMA, line, "Division by zero in constant expression");
                return 0;
            }
            *out /= rhs;
        }
    }
    return 1;
}

static int parse_const_expr(CompilerState *cs, int32_t *out_val) {
    if (!parse_const_term(cs, out_val)) return 0;
    while (cur(cs)->kind == TOK_PLUS || cur(cs)->kind == TOK_MINUS) {
        TokenKind op = cur(cs)->kind;
        int32_t rhs = 0;
        advance(cs);
        if (!parse_const_term(cs, &rhs)) return 0;
        *out_val = (op == TOK_PLUS) ? (*out_val + rhs) : (*out_val - rhs);
    }
    return 1;
}

static int parse_dim_list(CompilerState *cs, Symbol *sym, uint16_t line) {
    uint8_t ndim = 0;
    if (!expect(cs, TOK_LPAREN, "'(' in dimension list")) return 0;

    do {
        int32_t lo = 1, hi = 1;
        if (ndim >= FN_MAX_DIMS) {
            fn_error(cs, DIAG_UNSUPPORTED, line, "Array exceeds %u dimensions", FN_MAX_DIMS);
            return 0;
        }
        if (match(cs, TOK_STAR)) {
            fn_error(cs, DIAG_UNSUPPORTED, line, "Assumed-size (*) arrays deferred to Phase 4");
            return 0;
        }
        if (!parse_const_expr(cs, &lo)) return 0;
        if (match(cs, TOK_COLON)) {
            if (match(cs, TOK_STAR)) {
                fn_error(cs, DIAG_UNSUPPORTED, line, "Assumed-size (*) arrays deferred to Phase 4");
                return 0;
            }
            if (!parse_const_expr(cs, &hi)) return 0;
        } else {
            hi = lo;
            lo = 1;
        }
        if (hi < lo || lo < -32768L || hi > 32767L) {
            fn_error(cs, DIAG_SEMA, line, "Invalid array dimension bounds %s:%s", fn_fmt_i32(lo), fn_fmt_i32(hi));
            return 0;
        }
        sym->dims[ndim].lo = (int16_t)lo;
        sym->dims[ndim].hi = (int16_t)hi;
        ndim++;
    } while (match(cs, TOK_COMMA));

    if (!expect(cs, TOK_RPAREN, "')' after dimension list")) return 0;
    sym->ndim = ndim;
    return 1;
}

static int begin_program_unit(CompilerState *cs, GlobalKind kind, const char *name,
                              FnType ret_type, uint16_t line) {
    int16_t gidx;
    GlobalSym *g;

    if (cs->in_unit) {
        fn_error(cs, DIAG_SYNTAX, line, "Missing END before new program unit '%s'", name);
        return 0;
    }
    fn_reset_unit(cs);
    sym_register_intrinsics(cs);

    cs->in_unit = 1;
    cs->unit_kind = kind;
    strncpy(cs->unit_name, name, 6);
    cs->unit_name[6] = '\0';

    gidx = glob_get_or_add(cs, cs->unit_name, kind, line);
    if (gidx < 0) return 0;
    g = &cs->globals[gidx];

    if (g->defined) {
        fn_error(cs, DIAG_SEMA, line, "Duplicate program unit '%s'", cs->unit_name);
        return 0;
    }
    if (kind == GLOB_FUNC && g->ret_type != TY_VOID && ret_type != TY_VOID && g->ret_type != ret_type) {
        fn_error(cs, DIAG_SEMA, line,
                 "FUNCTION '%s' return type conflicts with earlier call (%s vs %s)",
                 cs->unit_name, fn_type_name(ret_type), fn_type_name(g->ret_type));
        return 0;
    }
    g->defined = 1;
    if (ret_type != TY_VOID) {
        g->ret_type = ret_type;
    }
    cs->unit_global_idx = gidx;
    return 1;
}

static int parse_param_list(CompilerState *cs, uint16_t line) {
    uint8_t count = 0;
    GlobalSym *g = &cs->globals[cs->unit_global_idx];

    if (!expect(cs, TOK_LPAREN, "'(' for parameter list")) return 0;
    if (!match(cs, TOK_RPAREN)) {
        do {
            const char *pname;
            int16_t existing, sidx;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected dummy parameter name");
                return 0;
            }
            if (count >= FN_MAX_PARAMS) {
                fn_error(cs, DIAG_LIMIT, line, "Too many parameters (max %u)", FN_MAX_PARAMS);
                return 0;
            }
            pname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (strcmp(pname, cs->unit_name) == 0) {
                fn_error(cs, DIAG_SEMA, line, "Dummy parameter '%s' conflicts with unit name", pname);
                return 0;
            }
            existing = sym_find(cs, pname);
            if (existing >= 0 && cs->syms[existing].sclass == SC_DUMMY) {
                fn_error(cs, DIAG_SEMA, line, "Duplicate dummy parameter '%s'", pname);
                return 0;
            }
            if (existing >= 0 && cs->syms[existing].sclass == SC_INTRINSIC) {
                /* Dummy parameter shadows intrinsic name */
                cs->syms[existing].sclass = SC_DUMMY;
                cs->syms[existing].type = sym_implicit_type(cs, pname);
                cs->syms[existing].elem_size = sym_type_size(cs->syms[existing].type);
                cs->syms[existing].explicit_type = 0;
                sidx = existing;
            } else {
                sidx = sym_declare(cs, pname, sym_implicit_type(cs, pname), SC_DUMMY, 0, line);
                if (sidx < 0) return 0;
            }
            cs->syms[sidx].addr_or_off = count;
            cs->syms[sidx].param_slot = count;
            count++;
        } while (match(cs, TOK_COMMA));

        if (!expect(cs, TOK_RPAREN, "')' after parameter list")) return 0;
    }

    if (g->has_arity && g->arity != count) {
        fn_error(cs, DIAG_SEMA, line,
                 "Subprogram '%s' defined with %u params, but called earlier with %u args (line %u)",
                 g->name, count, g->arity, g->first_ref_line);
        return 0;
    }
    g->arity = count;
    g->has_arity = 1;
    return 1;
}


/* =========================================================================
 * Phase 4A: COMMON Blocks & DATA Initialization (with Nested Implied-DO)
 * ========================================================================= */

typedef struct {
    const char *name;
    int32_t     val;
} ImpliedDoEnv;

#define FN_MAX_IMP_DO_DEPTH 4

static int parse_data_const_expr_env(CompilerState *cs, const ImpliedDoEnv *env,
                                     uint8_t env_depth, int32_t *out);

static int parse_data_const_primary(CompilerState *cs, const ImpliedDoEnv *env,
                                    uint8_t env_depth, int32_t *out) {
    uint16_t line = cur(cs)->line;
    if (match(cs, TOK_PLUS)) {
        return parse_data_const_primary(cs, env, env_depth, out);
    }
    if (match(cs, TOK_MINUS)) {
        int32_t sub = 0;
        if (!parse_data_const_primary(cs, env, env_depth, &sub)) return 0;
        *out = -sub;
        return 1;
    }
    if (match(cs, TOK_LPAREN)) {
        if (!parse_data_const_expr_env(cs, env, env_depth, out)) return 0;
        return expect(cs, TOK_RPAREN, "')' in constant expression");
    }
    if (cur(cs)->kind == TOK_INT) {
        *out = cur(cs)->ival;
        advance(cs);
        return 1;
    }
    if (cur(cs)->kind == TOK_IDENT) {
        const char *name = fn_pool_str(cs, cur(cs)->str_off);
        int i;
        int16_t sidx;
        for (i = (int)env_depth - 1; i >= 0; i--) {
            if (strcmp(env[i].name, name) == 0) {
                *out = env[i].val;
                advance(cs);
                return 1;
            }
        }
        sidx = sym_find(cs, name);
        if (sidx >= 0 && cs->syms[sidx].sclass == SC_PARAM_CONST) {
            *out = cs->syms[sidx].const_val;
            advance(cs);
            return 1;
        }
        fn_error(cs, DIAG_SEMA, line,
                 "'%s' is not a PARAMETER or active implied-DO variable in DATA", name);
        return 0;
    }
    fn_error(cs, DIAG_SYNTAX, line, "Expected integer constant expression in DATA");
    return 0;
}

static int parse_data_const_term(CompilerState *cs, const ImpliedDoEnv *env,
                                 uint8_t env_depth, int32_t *out) {
    if (!parse_data_const_primary(cs, env, env_depth, out)) return 0;
    while (cur(cs)->kind == TOK_STAR || cur(cs)->kind == TOK_SLASH) {
        TokenKind op = cur(cs)->kind;
        uint16_t line = cur(cs)->line;
        int32_t rhs = 0;
        advance(cs);
        if (!parse_data_const_primary(cs, env, env_depth, &rhs)) return 0;
        if (op == TOK_STAR) {
            *out *= rhs;
        } else {
            if (rhs == 0) {
                fn_error(cs, DIAG_SEMA, line, "Division by zero in DATA constant expression");
                return 0;
            }
            *out /= rhs;
        }
    }
    return 1;
}

static int parse_data_const_expr_env(CompilerState *cs, const ImpliedDoEnv *env,
                                     uint8_t env_depth, int32_t *out) {
    if (!parse_data_const_term(cs, env, env_depth, out)) return 0;
    while (cur(cs)->kind == TOK_PLUS || cur(cs)->kind == TOK_MINUS) {
        TokenKind op = cur(cs)->kind;
        int32_t rhs = 0;
        advance(cs);
        if (!parse_data_const_term(cs, env, env_depth, &rhs)) return 0;
        *out = (op == TOK_PLUS) ? (*out + rhs) : (*out - rhs);
    }
    return 1;
}

/* Parse: COMMON [/[name]/] vlist [[,] /[name]/ vlist ...] */
static int parse_common_stmt(CompilerState *cs, uint16_t line) {
    int16_t cidx = -1;
    int need_item = 1;

    while (cur(cs)->kind != TOK_EOL) {
        if (match(cs, TOK_CONCAT)) {
            cidx = common_get_or_add(cs, "", line);
            if (cidx < 0) return 0;
            need_item = 1;
        } else if (match(cs, TOK_SLASH)) {
            const char *bname = "";
            if (!match(cs, TOK_SLASH)) {
                if (cur(cs)->kind != TOK_IDENT) {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected COMMON block name or '/'");
                    return 0;
                }
                bname = fn_pool_str(cs, cur(cs)->str_off);
                advance(cs);
                if (!expect(cs, TOK_SLASH, "'/' after COMMON block name")) return 0;
            }
            cidx = common_get_or_add(cs, bname, line);
            if (cidx < 0) return 0;
            need_item = 1;
        } else if (cidx < 0) {
            cidx = common_get_or_add(cs, "", line);
            if (cidx < 0) return 0;
        }

        if (cur(cs)->kind != TOK_IDENT) {
            if (need_item) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected variable or array name in COMMON");
                return 0;
            }
            break;
        }

        {
            const char *vname = fn_pool_str(cs, cur(cs)->str_off);
            int16_t sidx = sym_find(cs, vname);
            Symbol *sym;

            advance(cs);
            if (sidx >= 0) {
                sym = &cs->syms[sidx];
                if (sym->sclass == SC_COMMON) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Variable '%s' appears in COMMON more than once", vname);
                    return 0;
                }
                if (sym->sclass == SC_DUMMY || sym->sclass == SC_RETVAL ||
                    sym->sclass == SC_PARAM_CONST || sym->sclass == SC_EXTERNAL) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Dummy/function/constant '%s' cannot appear in COMMON", vname);
                    return 0;
                }
                if (sym->sclass == SC_INTRINSIC) {
                    if (sym->explicit_intrinsic) {
                        fn_error(cs, DIAG_SEMA, line,
                                 "INTRINSIC '%s' cannot appear in COMMON", vname);
                        return 0;
                    }
                    sym->type = sym_implicit_type(cs, vname);
                    sym->elem_size = sym_type_size(sym->type);
                }
                sym->sclass = SC_COMMON;
            } else {
                sidx = sym_declare(cs, vname, sym_implicit_type(cs, vname), SC_COMMON, 0, line);
                if (sidx < 0) return 0;
                sym = &cs->syms[sidx];
            }

            if (cs->unit_common_seq == 255) {
                fn_error(cs, DIAG_LIMIT, line, "Too many COMMON members in unit");
                return 0;
            }
            sym->common_idx = (int8_t)cidx;
            sym->common_order = cs->unit_common_seq++;

            if (cur(cs)->kind == TOK_LPAREN) {
                if (sym->ndim > 0) {
                    fn_error(cs, DIAG_SEMA, line, "Duplicate dimensions for '%s' in COMMON", vname);
                    return 0;
                }
                if (!parse_dim_list(cs, sym, line)) return 0;
            }
            need_item = 0;
        }

        if (match(cs, TOK_COMMA)) {
            if (cur(cs)->kind == TOK_SLASH || cur(cs)->kind == TOK_CONCAT) {
                continue;
            }
            need_item = 1;
            continue;
        }
        if (cur(cs)->kind == TOK_SLASH || cur(cs)->kind == TOK_CONCAT) {
            continue;
        }
        break;
    }

    return expect_eol(cs);
}

typedef struct {
    uint16_t val_pos;        /* Token index inside current / clist / */
    uint32_t rem_reps;       /* Remaining repeats of cur_val         */
    uint32_t cur_val;
    FnType   cur_type;
    uint8_t  at_end;
} DataValStream;

/* Parse a single constant value (excluding repeat prefix) in DATA / clist /
 * Note: ANSI F77 9.1 clist items are signed constants or PARAMETER names;
 * unparenthesized '/' is the closing DATA delimiter, NOT division! */
static int parse_single_data_value(CompilerState *cs, uint32_t *out_val, FnType *out_ty) {
    uint16_t line = cur(cs)->line;
    int neg = 0;

    if (match(cs, TOK_TRUE)) {
        *out_val = 1;
        *out_ty = TY_LOGICAL16;
        return 1;
    }
    if (match(cs, TOK_FALSE)) {
        *out_val = 0;
        *out_ty = TY_LOGICAL16;
        return 1;
    }
    if (cur(cs)->kind == TOK_REAL) {
        *out_val = fn_parse_real32_bits(fn_pool_str(cs, cur(cs)->str_off), 0);
        *out_ty = TY_REAL32;
        advance(cs);
        return 1;
    }
    if (cur(cs)->kind == TOK_STRING) {
        *out_val = cur(cs)->str_off;
        *out_ty = TY_CHAR;
        advance(cs);
        return 1;
    }
    if (cur(cs)->kind == TOK_LPAREN) {
        int32_t iv = 0;
        advance(cs);
        if (!parse_const_expr(cs, &iv)) return 0;
        if (!expect(cs, TOK_RPAREN, "')' in DATA constant")) return 0;
        if (!check_int16_range(cs, iv, line)) return 0;
        *out_val = (uint16_t)(int16_t)iv;
        *out_ty = TY_INT16;
        return 1;
    }

    if (match(cs, TOK_PLUS)) {
        neg = 0;
    } else if (match(cs, TOK_MINUS)) {
        neg = 1;
    }

    if (cur(cs)->kind == TOK_REAL) {
        *out_val = fn_parse_real32_bits(fn_pool_str(cs, cur(cs)->str_off), neg);
        *out_ty = TY_REAL32;
        advance(cs);
        return 1;
    }
    if (cur(cs)->kind == TOK_INT) {
        int32_t iv = neg ? -cur(cs)->ival : cur(cs)->ival;
        advance(cs);
        *out_val = (uint32_t)iv;
        *out_ty = (iv < -32768L || iv > 32767L) ? TY_INT32 : TY_INT16;
        return 1;
    }
    if (cur(cs)->kind == TOK_IDENT) {
        const char *cname = fn_pool_str(cs, cur(cs)->str_off);
        int16_t sidx = sym_find(cs, cname);
        int32_t iv;
        if (sidx < 0 || cs->syms[sidx].sclass != SC_PARAM_CONST) {
            fn_error(cs, DIAG_SEMA, line, "'%s' is not a PARAMETER constant in DATA", cname);
            return 0;
        }
        advance(cs);
        if (cs->syms[sidx].type == TY_CHAR) {
            if (neg) {
                fn_error(cs, DIAG_SEMA, line, "Cannot negate CHARACTER PARAMETER '%s' in DATA", cname);
                return 0;
            }
            *out_val = cs->syms[sidx].const_str_off;
            *out_ty = TY_CHAR;
            return 1;
        }
        iv = neg ? -cs->syms[sidx].const_val : cs->syms[sidx].const_val;
        if (!check_int16_range(cs, iv, line)) return 0;
        *out_val = (uint16_t)(int16_t)iv;
        *out_ty = TY_INT16;
        return 1;
    }

    fn_error(cs, DIAG_SYNTAX, line, "Expected constant in DATA value list");
    return 0;
}

/* Advance DataValStream to load the next [repeat *] constant item from toks[] */
static int data_stream_load_next(CompilerState *cs, DataValStream *vs, uint16_t line) {
    uint16_t saved_pos = cs->tok_pos;
    int32_t rep = 1;

    cs->tok_pos = vs->val_pos;
    if (cur(cs)->kind == TOK_SLASH) {
        vs->at_end = 1;
        cs->tok_pos = saved_pos;
        return 1;
    }

    /* Check for `repeat * value` where repeat is positive integer literal or PARAMETER */
    if ((cur(cs)->kind == TOK_INT || cur(cs)->kind == TOK_IDENT) &&
        peek(cs, 1)->kind == TOK_STAR) {
        uint16_t rline = cur(cs)->line;
        if (cur(cs)->kind == TOK_INT) {
            rep = cur(cs)->ival;
            advance(cs);
        } else {
            const char *rname = fn_pool_str(cs, cur(cs)->str_off);
            int16_t rsidx = sym_find(cs, rname);
            if (rsidx < 0 || cs->syms[rsidx].sclass != SC_PARAM_CONST) {
                cs->tok_pos = saved_pos;
                fn_error(cs, DIAG_SEMA, rline,
                         "DATA repeat count '%s' must be a positive PARAMETER or integer constant", rname);
                return 0;
            }
            rep = cs->syms[rsidx].const_val;
            advance(cs);
        }
        if (rep <= 0 || rep > 32767L) {
            cs->tok_pos = saved_pos;
            fn_error(cs, DIAG_SEMA, rline,
                     "DATA repeat count %s must be >= 1", fn_fmt_i32(rep));
            return 0;
        }
        advance(cs); /* consume '*' */
    }

    if (!parse_single_data_value(cs, &vs->cur_val, &vs->cur_type)) {
        cs->tok_pos = saved_pos;
        return 0;
    }
    vs->rem_reps = (uint32_t)rep;

    if (cur(cs)->kind == TOK_COMMA) {
        advance(cs);
        if (cur(cs)->kind == TOK_SLASH) {
            cs->tok_pos = saved_pos;
            fn_error(cs, DIAG_SYNTAX, line, "Trailing ',' before '/' in DATA constant list");
            return 0;
        }
    } else if (cur(cs)->kind != TOK_SLASH) {
        cs->tok_pos = saved_pos;
        fn_error(cs, DIAG_SYNTAX, line, "Expected ',' or '/' in DATA constant list");
        return 0;
    }

    vs->val_pos = cs->tok_pos;
    cs->tok_pos = saved_pos;
    return 1;
}

static int queue_unit_data_span(CompilerState *cs, int16_t sidx, uint16_t elem_idx,
                                uint16_t count, uint32_t val, FnType val_ty, uint16_t line) {
    UnitDataItem *ud;
    FnType target_ty = cs->syms[sidx].type;
    if (count == 0) return 1;

    if (target_ty != val_ty) {
        if (is_num_type(target_ty) && is_num_type(val_ty)) {
            if (target_ty == TY_REAL32 && (val_ty == TY_INT16 || val_ty == TY_INT32)) {
                val = fn_parse_real32_bits(fn_fmt_i32((int32_t)val), 0);
                val_ty = TY_REAL32;
            } else if (target_ty == TY_INT32 && val_ty == TY_INT16) {
                val_ty = TY_INT32;
            } else if (target_ty == TY_INT16 && val_ty == TY_INT32) {
                if (!check_int16_range(cs, (int32_t)val, line)) return 0;
                val_ty = TY_INT16;
            } else {
                fn_error(cs, DIAG_SEMA, line, "DATA value type (%s) does not match '%s' (%s)",
                         fn_type_name(val_ty), fn_pool_str(cs, cs->syms[sidx].name_off),
                         fn_type_name(target_ty));
                return 0;
            }
        } else {
            fn_error(cs, DIAG_SEMA, line, "DATA value type (%s) does not match '%s' (%s)",
                     fn_type_name(val_ty), fn_pool_str(cs, cs->syms[sidx].name_off),
                     fn_type_name(target_ty));
            return 0;
        }
    }

    if (cs->unit_data_count > 0) {
        UnitDataItem *prev = &cs->unit_data[cs->unit_data_count - 1];
        int same_val = (val_ty == TY_CHAR) ? (prev->str_off == (uint16_t)val)
                       : (val_ty == TY_INT32 || val_ty == TY_REAL32) ? (prev->val32 == val)
                       : (prev->val == (uint16_t)val);
        if (prev->sym_idx == sidx && same_val && prev->val_type == val_ty &&
            (uint32_t)prev->elem_idx + prev->count == elem_idx) {
            prev->count = (uint16_t)(prev->count + count);
            return 1;
        }
    }
    if (cs->unit_data_count >= FN_MAX_UNIT_DATA) {
        fn_error(cs, DIAG_LIMIT, line, "Too many DATA items in unit (max %u)", FN_MAX_UNIT_DATA);
        return 0;
    }
    ud = &cs->unit_data[cs->unit_data_count++];
    ud->sym_idx = sidx;
    ud->elem_idx = elem_idx;
    ud->count = count;
    ud->val = (val_ty == TY_CHAR) ? 0u : (uint16_t)(val & 0xFFFFu);
    ud->val32 = val;
    ud->str_off = (val_ty == TY_CHAR) ? (uint16_t)val : 0u;
    ud->val_type = val_ty;
    ud->line = line;
    return 1;
}

static int consume_data_for_target(CompilerState *cs, DataValStream *vs,
                                   int16_t sidx, uint16_t start_elem, uint32_t elem_count,
                                   uint16_t line) {
    uint32_t done = 0;
    while (done < elem_count) {
        uint32_t take;
        if (vs->rem_reps == 0) {
            if (!data_stream_load_next(cs, vs, line)) return 0;
            if (vs->at_end) {
                fn_error(cs, DIAG_SEMA, line,
                         "Insufficient DATA constants for target '%s'",
                         fn_pool_str(cs, cs->syms[sidx].name_off));
                return 0;
            }
        }
        take = elem_count - done;
        if (vs->rem_reps < take) {
            take = vs->rem_reps;
        }
        if (!queue_unit_data_span(cs, sidx, (uint16_t)(start_elem + done),
                                  (uint16_t)take, vs->cur_val, vs->cur_type, line)) {
            return 0;
        }
        vs->rem_reps -= take;
        done += take;
    }
    return 1;
}

static uint32_t sym_total_elems(const Symbol *sym) {
    uint32_t total = 1;
    uint8_t d;
    for (d = 0; d < sym->ndim; d++) {
        total *= (uint32_t)((int32_t)sym->dims[d].hi - (int32_t)sym->dims[d].lo + 1);
    }
    return total;
}

/* Scan matching ')' at current depth to find `, var = e1, e2 [, e3])` of implied-DO */
static int find_implied_do_control_comma(const CompilerState *cs, uint16_t lparen_pos,
                                         uint16_t *out_comma_pos, uint16_t *out_rparen_pos) {
    uint16_t p = (uint16_t)(lparen_pos + 1u);
    int depth = 0;
    int last_comma = -1;

    while (p < cs->tok_count && cs->toks[p].kind != TOK_EOL) {
        TokenKind k = cs->toks[p].kind;
        if (k == TOK_LPAREN) {
            depth++;
        } else if (k == TOK_RPAREN) {
            if (depth == 0) {
                if (last_comma < 0) return 0;
                *out_comma_pos = (uint16_t)last_comma;
                *out_rparen_pos = p;
                return 1;
            }
            depth--;
        } else if (k == TOK_COMMA && depth == 0) {
            /* Look for `, IDENT =` at top level of (...) */
            if (p + 2u < cs->tok_count &&
                cs->toks[p + 1u].kind == TOK_IDENT &&
                cs->toks[p + 2u].kind == TOK_ASSIGN) {
                last_comma = (int)p;
            }
        }
        p++;
    }
    return 0;
}

static int eval_data_nlist_range(CompilerState *cs, uint16_t start_pos, uint16_t end_pos,
                                 ImpliedDoEnv *env, uint8_t env_depth,
                                 DataValStream *vs, uint16_t line) {
    cs->tok_pos = start_pos;
    while (cs->tok_pos < end_pos) {
        if (cur(cs)->kind == TOK_LPAREN) {
            uint16_t lparen = cs->tok_pos;
            uint16_t ctrl_comma = 0, rparen = 0;
            const char *ivar_name;
            int32_t e1 = 0, e2 = 0, e3 = 1;
            int32_t count, iter;

            if (env_depth >= FN_MAX_IMP_DO_DEPTH) {
                fn_error(cs, DIAG_LIMIT, line, "Nested implied-DO in DATA exceeds depth %u",
                         FN_MAX_IMP_DO_DEPTH);
                return 0;
            }
            if (!find_implied_do_control_comma(cs, lparen, &ctrl_comma, &rparen) || rparen >= end_pos) {
                fn_error(cs, DIAG_SYNTAX, line, "Malformed implied-DO in DATA statement");
                return 0;
            }

            /* Parse control clause: `, IVAR = E1, E2 [, E3] )` */
            cs->tok_pos = (uint16_t)(ctrl_comma + 1u);
            ivar_name = fn_pool_str(cs, cur(cs)->str_off);
            /* Ensure implied-DO variable is valid INTEGER (implicit or explicit) */
            {
                int16_t iv_sidx = sym_find(cs, ivar_name);
                FnType iv_ty = (iv_sidx >= 0) ? cs->syms[iv_sidx].type : sym_implicit_type(cs, ivar_name);
                if (iv_ty != TY_INT16) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Implied-DO variable '%s' in DATA must be INTEGER", ivar_name);
                    return 0;
                }
            }
            advance(cs); /* IDENT */
            advance(cs); /* '='   */
            if (!parse_data_const_expr_env(cs, env, env_depth, &e1)) return 0;
            if (!expect(cs, TOK_COMMA, "',' in DATA implied-DO")) return 0;
            if (!parse_data_const_expr_env(cs, env, env_depth, &e2)) return 0;
            if (match(cs, TOK_COMMA)) {
                if (!parse_data_const_expr_env(cs, env, env_depth, &e3)) return 0;
            }
            if (cs->tok_pos != rparen) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected ')' closing implied-DO in DATA");
                return 0;
            }
            if (e3 == 0) {
                fn_error(cs, DIAG_SEMA, line, "DATA implied-DO step cannot be 0");
                return 0;
            }

            /* ANSI F77 trip count: MAX(INT((e2 - e1 + e3) / e3), 0) */
            if ((e3 > 0 && e2 >= e1) || (e3 < 0 && e2 <= e1)) {
                count = (e2 - e1 + e3) / e3;
            } else {
                count = 0;
            }

            for (iter = 0; iter < count; iter++) {
                env[env_depth].name = ivar_name;
                env[env_depth].val = e1 + iter * e3;
                if (!eval_data_nlist_range(cs, (uint16_t)(lparen + 1u), ctrl_comma,
                                           env, (uint8_t)(env_depth + 1u), vs, line)) {
                    return 0;
                }
            }
            cs->tok_pos = (uint16_t)(rparen + 1u);
        } else if (cur(cs)->kind == TOK_IDENT) {
            const char *vname = fn_pool_str(cs, cur(cs)->str_off);
            int16_t sidx = sym_resolve_var(cs, vname, line);
            Symbol *sym;

            if (sidx < 0) return 0;
            advance(cs);
            sym = &cs->syms[sidx];

            if (sym->sclass == SC_DUMMY || sym->sclass == SC_PARAM_CONST ||
                sym->sclass == SC_RETVAL || sym->sclass == SC_EXTERNAL ||
                sym->sclass == SC_INTRINSIC) {
                fn_error(cs, DIAG_SEMA, line,
                         "Cannot initialize dummy/function/constant '%s' in DATA", vname);
                return 0;
            }
            if (cs->unit_kind == GLOB_BLOCKDATA && sym->sclass != SC_COMMON) {
                fn_error(cs, DIAG_SEMA, line,
                         "BLOCK DATA can only initialize variables in COMMON ('%s')", vname);
                return 0;
            }
            if (sym->sclass == SC_COMMON && sym->common_idx >= 0) {
                if (cs->unit_kind == GLOB_BLOCKDATA && cs->commons[sym->common_idx].name[0] == '\0') {
                    fn_error(cs, DIAG_SEMA, line, "Blank COMMON cannot be initialized in BLOCK DATA");
                    return 0;
                }
                cs->commons[sym->common_idx].has_data = 1;
            }

            if (match(cs, TOK_LPAREN)) {
                uint8_t d = 0;
                uint32_t flat_idx = 0;
                uint32_t stride = 1;
                if (sym->ndim == 0) {
                    fn_error(cs, DIAG_SEMA, line, "'%s' is not an array in DATA", vname);
                    return 0;
                }
                do {
                    int32_t sub_v = 0;
                    if (d >= sym->ndim) {
                        fn_error(cs, DIAG_SEMA, line,
                                 "Too many subscripts for '%s' in DATA", vname);
                        return 0;
                    }
                    if (!parse_data_const_expr_env(cs, env, env_depth, &sub_v)) return 0;
                    if (sub_v < sym->dims[d].lo || sub_v > sym->dims[d].hi) {
                        fn_error(cs, DIAG_SEMA, line,
                                 "DATA subscript %s out of bounds (%d:%d) for '%s'",
                                 fn_fmt_i32(sub_v), sym->dims[d].lo, sym->dims[d].hi, vname);
                        return 0;
                    }
                    flat_idx += (uint32_t)(sub_v - sym->dims[d].lo) * stride;
                    stride *= (uint32_t)((int32_t)sym->dims[d].hi - (int32_t)sym->dims[d].lo + 1);
                    d++;
                } while (match(cs, TOK_COMMA));

                if (!expect(cs, TOK_RPAREN, "')' after DATA subscripts")) return 0;
                if (d != sym->ndim) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Array '%s' expects %u subscripts in DATA, got %u",
                             vname, sym->ndim, d);
                    return 0;
                }
                if (!consume_data_for_target(cs, vs, sidx, (uint16_t)flat_idx, 1u, line)) return 0;
            } else if (sym->ndim > 0) {
                uint32_t elems = sym_total_elems(sym);
                if (!consume_data_for_target(cs, vs, sidx, 0u, elems, line)) return 0;
            } else {
                if (!consume_data_for_target(cs, vs, sidx, 0u, 1u, line)) return 0;
            }
        } else {
            fn_error(cs, DIAG_SYNTAX, line, "Expected variable, array, or implied-DO in DATA");
            return 0;
        }

        if (cs->tok_pos < end_pos) {
            if (!expect(cs, TOK_COMMA, "',' in DATA target list")) return 0;
        }
    }
    return 1;
}

/* Parse full DATA statement: DATA nlist / clist / [[,] nlist / clist / ...] */
static int parse_data_stmt(CompilerState *cs, uint16_t line) {
    while (cur(cs)->kind != TOK_EOL) {
        uint16_t nlist_start = cs->tok_pos;
        uint16_t slash1_pos = 0, slash2_pos = 0;
        int depth = 0;
        DataValStream vs;
        ImpliedDoEnv env[FN_MAX_IMP_DO_DEPTH];

        /* 1. Locate top-level `/` opening clist (slashes inside `(...)` are division!) */
        while (cur(cs)->kind != TOK_EOL) {
            if (cur(cs)->kind == TOK_LPAREN) depth++;
            else if (cur(cs)->kind == TOK_RPAREN && depth > 0) depth--;
            else if (cur(cs)->kind == TOK_SLASH && depth == 0) {
                slash1_pos = cs->tok_pos;
                break;
            }
            advance(cs);
        }
        if (slash1_pos == 0 || slash1_pos == nlist_start) {
            fn_error(cs, DIAG_SYNTAX, line, "Expected target list followed by '/' in DATA");
            return 0;
        }
        advance(cs); /* skip opening '/' */

        /* 2. Locate matching closing `/` of clist */
        depth = 0;
        while (cur(cs)->kind != TOK_EOL) {
            if (cur(cs)->kind == TOK_LPAREN) depth++;
            else if (cur(cs)->kind == TOK_RPAREN && depth > 0) depth--;
            else if (cur(cs)->kind == TOK_SLASH && depth == 0) {
                slash2_pos = cs->tok_pos;
                break;
            }
            advance(cs);
        }
        if (slash2_pos == 0 || slash2_pos == (uint16_t)(slash1_pos + 1u)) {
            fn_error(cs, DIAG_SYNTAX, line, "Expected constant list closed by '/' in DATA");
            return 0;
        }

        /* 3. Stream clist values into nlist targets */
        memset(&vs, 0, sizeof(vs));
        vs.val_pos = (uint16_t)(slash1_pos + 1u);

        if (!eval_data_nlist_range(cs, nlist_start, slash1_pos, env, 0, &vs, line)) {
            return 0;
        }

        /* 4. Ensure no excess constants remain in / clist / */
        if (vs.rem_reps > 0) {
            fn_error(cs, DIAG_SEMA, line, "Excess DATA constants in DATA statement");
            return 0;
        }
        if (!data_stream_load_next(cs, &vs, line)) return 0;
        if (!vs.at_end) {
            fn_error(cs, DIAG_SEMA, line, "Excess DATA constants in DATA statement");
            return 0;
        }

        cs->tok_pos = (uint16_t)(slash2_pos + 1u);
        match(cs, TOK_COMMA); /* Optional comma before next nlist / clist / group */
    }
    return expect_eol(cs);
}

static int parse_char_len_spec(CompilerState *cs, uint16_t *out_len, int allow_assumed, uint16_t line) {
    *out_len = 1;
    if (!match(cs, TOK_STAR)) {
        return 1;
    }
    if (match(cs, TOK_LPAREN)) {
        if (match(cs, TOK_STAR)) {
            if (!expect(cs, TOK_RPAREN, "')' after *(*)")) return 0;
            if (!allow_assumed) {
                fn_error(cs, DIAG_SEMA, line, "CHARACTER*(*) not allowed in this context");
                return 0;
            }
            *out_len = 0; /* 0 = assumed length */
            return 1;
        }
        {
            int32_t clen = 0;
            if (!parse_const_expr(cs, &clen)) return 0;
            if (!expect(cs, TOK_RPAREN, "')' after CHARACTER*(len)")) return 0;
            if (clen < 1 || clen > FN_CHAR_MAX_LEN) {
                fn_error(cs, DIAG_SEMA, line, "CHARACTER length %s out of range (1..255)", fn_fmt_i32(clen));
                return 0;
            }
            *out_len = (uint16_t)clen;
            return 1;
        }
    }
    if (cur(cs)->kind != TOK_INT) {
        fn_error(cs, DIAG_SYNTAX, line, "Expected integer length or '(*)' after CHARACTER*");
        return 0;
    }
    if (cur(cs)->ival < 1 || cur(cs)->ival > FN_CHAR_MAX_LEN) {
        fn_error(cs, DIAG_SEMA, line, "CHARACTER length %s out of range (1..255)", fn_fmt_i32(cur(cs)->ival));
        return 0;
    }
    *out_len = (uint16_t)cur(cs)->ival;
    advance(cs);
    return 1;
}

static uint16_t pad_or_trunc_pool_str(CompilerState *cs, uint16_t src_off, uint16_t target_len) {
    char buf[FN_CHAR_MAX_LEN + 1];
    const char *src = fn_pool_str(cs, src_off);
    uint16_t slen = (uint16_t)strlen(src);
    uint16_t i;
    if (target_len > FN_CHAR_MAX_LEN) target_len = FN_CHAR_MAX_LEN;
    for (i = 0; i < target_len; i++) {
        buf[i] = (i < slen) ? src[i] : ' ';
    }
    buf[target_len] = '\0';
    return fn_pool_add(cs, buf, target_len);
}

static int parse_spec_stmt(CompilerState *cs) {
    uint16_t line = cur(cs)->line;
    FnType decl_ty = TY_VOID;

    if (parse_type_spec(cs, &decl_ty)) {
        uint16_t base_char_len = 1;
        if (decl_ty == TY_CHAR) {
            if (!parse_char_len_spec(cs, &base_char_len, 1, line)) return 0;
            match(cs, TOK_COMMA); /* Optional F77 comma: CHARACTER*10, A, B */
        }
        do {
            const char *vname;
            int16_t sidx;
            uint16_t item_char_len = base_char_len;
            int has_item_len = 0;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected identifier in type declaration");
                return 0;
            }
            vname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (decl_ty == TY_CHAR && cur(cs)->kind == TOK_STAR) {
                if (!parse_char_len_spec(cs, &item_char_len, 1, line)) return 0;
                has_item_len = 1;
            }

            /* Note: use SC_UNKNOWN so an unreferenced `INTEGER FUNC` can become SC_EXTERNAL
             * when called as `FUNC(X)`, while preserving SC_DUMMY / SC_RETVAL if already set! */
            sidx = sym_declare(cs, vname, decl_ty, SC_UNKNOWN, 1, line);
            if (sidx < 0) return 0;

            if (cur(cs)->kind == TOK_LPAREN) {
                if (cs->syms[sidx].sclass == SC_RETVAL || cs->syms[sidx].sclass == SC_EXTERNAL) {
                    fn_error(cs, DIAG_SEMA, line, "Procedure '%s' cannot be dimensioned", vname);
                    return 0;
                }
                if (cs->syms[sidx].ndim > 0) {
                    fn_error(cs, DIAG_SEMA, line, "Duplicate dimensions for '%s'", vname);
                    return 0;
                }
                if (cs->syms[sidx].sclass == SC_UNKNOWN ||
                    (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_intrinsic)) {
                    cs->syms[sidx].sclass = SC_LOCAL;
                }
                if (!parse_dim_list(cs, &cs->syms[sidx], line)) return 0;
            }
            if (decl_ty == TY_CHAR && !has_item_len && cur(cs)->kind == TOK_STAR) {
                if (!parse_char_len_spec(cs, &item_char_len, 1, line)) return 0;
            }
            if (decl_ty == TY_CHAR) {
                if (item_char_len == 0 && cs->syms[sidx].sclass == SC_RETVAL) {
                    fn_error(cs, DIAG_SEMA, line,
                             "CHARACTER*(*) return length not supported for FUNCTION '%s'", vname);
                    return 0;
                }
                cs->syms[sidx].char_len = item_char_len;
                cs->syms[sidx].elem_size = (item_char_len > 0) ? item_char_len : 1u;
            }
            if (cs->syms[sidx].sclass == SC_RETVAL && cs->unit_global_idx >= 0) {
                GlobalSym *g = &cs->globals[cs->unit_global_idx];
                if (g->ret_type != TY_VOID && g->ret_type != decl_ty) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Conflicting return type for FUNCTION '%s'", g->name);
                    return 0;
                }
                g->ret_type = decl_ty;
                if (decl_ty == TY_CHAR) {
                    g->ret_char_len = item_char_len;
                }
            }
        } while (match(cs, TOK_COMMA));
        return expect_eol(cs);
    }

    if (match(cs, KW_DIMENSION)) {
        do {
            const char *aname;
            int16_t sidx;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected array name in DIMENSION");
                return 0;
            }
            aname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            sidx = sym_find(cs, aname);
            if (sidx < 0) {
                sidx = sym_declare(cs, aname, sym_implicit_type(cs, aname), SC_LOCAL, 0, line);
                if (sidx < 0) return 0;
            } else if (cs->syms[sidx].sclass == SC_UNKNOWN ||
                       (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_intrinsic)) {
                if (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_intrinsic) {
                    cs->syms[sidx].type = sym_implicit_type(cs, aname);
                    cs->syms[sidx].elem_size = sym_type_size(cs->syms[sidx].type);
                }
                cs->syms[sidx].sclass = SC_LOCAL;
            } else if (cs->syms[sidx].sclass != SC_LOCAL && cs->syms[sidx].sclass != SC_DUMMY &&
                       cs->syms[sidx].sclass != SC_COMMON) {
                fn_error(cs, DIAG_SEMA, line, "Cannot DIMENSION '%s'", aname);
                return 0;
            }
            if (cs->syms[sidx].ndim > 0) {
                fn_error(cs, DIAG_SEMA, line, "Duplicate DIMENSION for '%s'", aname);
                return 0;
            }
            if (!parse_dim_list(cs, &cs->syms[sidx], line)) return 0;
        } while (match(cs, TOK_COMMA));
        return expect_eol(cs);
    }

    if (match(cs, KW_PARAMETER)) {
        if (!expect(cs, TOK_LPAREN, "'(' after PARAMETER")) return 0;
        do {
            const char *cname;
            int32_t cval = 0;
            int16_t sidx;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected constant name in PARAMETER");
                return 0;
            }
            cname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (!expect(cs, TOK_ASSIGN, "'=' in PARAMETER")) return 0;
            if (cur(cs)->kind == TOK_STRING) {
                uint16_t raw_off = cur(cs)->str_off;
                uint16_t slen = (uint16_t)strlen(fn_pool_str(cs, raw_off));
                advance(cs);
                if (slen == 0) slen = 1;
                sidx = sym_find(cs, cname);
                if (sidx < 0) {
                    sidx = sym_declare(cs, cname, TY_CHAR, SC_PARAM_CONST, 0, line);
                    if (sidx < 0) return 0;
                    cs->syms[sidx].char_len = slen;
                    cs->syms[sidx].elem_size = slen;
                } else if ((cs->syms[sidx].sclass == SC_UNKNOWN ||
                            (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_intrinsic)) &&
                           (!cs->syms[sidx].explicit_type || cs->syms[sidx].type == TY_CHAR)) {
                    cs->syms[sidx].type = TY_CHAR;
                    cs->syms[sidx].sclass = SC_PARAM_CONST;
                    if (!cs->syms[sidx].explicit_type || cs->syms[sidx].char_len == 0) {
                        cs->syms[sidx].char_len = slen;
                        cs->syms[sidx].elem_size = slen;
                    }
                } else {
                    fn_error(cs, DIAG_SEMA, line,
                             "Conflicting type or storage class for CHARACTER PARAMETER '%s'", cname);
                    return 0;
                }
                cs->syms[sidx].const_str_off = pad_or_trunc_pool_str(cs, raw_off, cs->syms[sidx].char_len);
                if (cs->diag_kind != DIAG_NONE) return 0;
            } else if (cur(cs)->kind == TOK_REAL ||
                       ((cur(cs)->kind == TOK_MINUS || cur(cs)->kind == TOK_PLUS) &&
                        peek(cs, 1)->kind == TOK_REAL)) {
                int neg = 0;
                uint32_t fbits;
                if (match(cs, TOK_MINUS)) neg = 1;
                else (void)match(cs, TOK_PLUS);
                fbits = fn_parse_real32_bits(fn_pool_str(cs, cur(cs)->str_off), neg);
                advance(cs);
                sidx = sym_find(cs, cname);
                if (sidx < 0) {
                    sidx = sym_declare(cs, cname, TY_REAL32, SC_PARAM_CONST, 0, line);
                    if (sidx < 0) return 0;
                } else if (cs->syms[sidx].sclass == SC_UNKNOWN ||
                           (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_intrinsic)) {
                    cs->syms[sidx].type = TY_REAL32;
                    cs->syms[sidx].elem_size = 4;
                    cs->syms[sidx].char_len = 0;
                    cs->syms[sidx].sclass = SC_PARAM_CONST;
                } else {
                    fn_error(cs, DIAG_SEMA, line, "Cannot redefine '%s' as PARAMETER", cname);
                    return 0;
                }
                cs->syms[sidx].const_val = (int32_t)fbits;
            } else {
                FnType pty = TY_INT16;
                if (!parse_const_expr(cs, &cval)) return 0;
                if (cval < -32768L || cval > 32767L) pty = TY_INT32;
                sidx = sym_find(cs, cname);
                if (sidx < 0) {
                    sidx = sym_declare(cs, cname, pty, SC_PARAM_CONST, 0, line);
                    if (sidx < 0) return 0;
                } else if (cs->syms[sidx].sclass == SC_UNKNOWN ||
                           (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_intrinsic)) {
                    if (cs->syms[sidx].explicit_type && !is_num_type(cs->syms[sidx].type)) {
                        fn_error(cs, DIAG_SEMA, line, "PARAMETER '%s' type mismatch", cname);
                        return 0;
                    }
                    if (!cs->syms[sidx].explicit_type) {
                        cs->syms[sidx].type = pty;
                        cs->syms[sidx].elem_size = sym_type_size(pty);
                    }
                    cs->syms[sidx].char_len = 0;
                    cs->syms[sidx].sclass = SC_PARAM_CONST;
                } else {
                    fn_error(cs, DIAG_SEMA, line, "Cannot redefine '%s' as PARAMETER", cname);
                    return 0;
                }
                if (cs->syms[sidx].type == TY_REAL32) {
                    cs->syms[sidx].const_val = (int32_t)fn_parse_real32_bits(fn_fmt_i32(cval), 0);
                } else {
                    cs->syms[sidx].const_val = cval;
                }
            }
        } while (match(cs, TOK_COMMA));
        if (!expect(cs, TOK_RPAREN, "')' after PARAMETER")) return 0;
        return expect_eol(cs);
    }

    if (match(cs, KW_EXTERNAL)) {
        do {
            const char *ename;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected procedure name after EXTERNAL");
                return 0;
            }
            ename = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (sym_declare(cs, ename, sym_implicit_type(cs, ename), SC_EXTERNAL, 0, line) < 0) {
                return 0;
            }
        } while (match(cs, TOK_COMMA));
        return expect_eol(cs);
    }

    if (match(cs, KW_INTRINSIC)) {
        do {
            const char *iname;
            int16_t sidx;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected intrinsic name after INTRINSIC");
                return 0;
            }
            iname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            sidx = sym_find(cs, iname);
            if (sidx < 0 || cs->syms[sidx].sclass != SC_INTRINSIC) {
                fn_error(cs, DIAG_UNSUPPORTED, line, "Intrinsic '%s' not supported in v1", iname);
                return 0;
            }
            cs->syms[sidx].explicit_type = 1;
            cs->syms[sidx].explicit_intrinsic = 1;
        } while (match(cs, TOK_COMMA));
        return expect_eol(cs);
    }

    if (match(cs, KW_COMMON)) {
        return parse_common_stmt(cs, line);
    }
    if (match(cs, KW_EQUIVALENCE)) {
        fn_error(cs, DIAG_UNSUPPORTED, line, "EQUIVALENCE deferred to Phase 4");
        return 0;
    }
    if (match(cs, KW_DATA)) {
        return parse_data_stmt(cs, line);
    }
    if (match(cs, KW_IMPLICIT)) {
        fn_error(cs, DIAG_UNSUPPORTED, line, "IMPLICIT statements deferred to Phase 4");
        return 0;
    }
    if (match(cs, KW_SAVE)) {
        /* All v1 locals reside in static storage; validate optional identifier list */
        if (cur(cs)->kind != TOK_EOL) {
            do {
                if (cur(cs)->kind != TOK_IDENT) {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected variable name in SAVE");
                    return 0;
                }
                advance(cs);
            } while (match(cs, TOK_COMMA));
        }
        return expect_eol(cs);
    }

    return -1;
}

static int validate_intrinsic_call(CompilerState *cs, const Symbol *sym,
                                   int16_t first_arg, uint8_t argc, uint16_t line) {
    IntrinsicId id = (IntrinsicId)sym->addr_or_off;
    int16_t cur_arg = first_arg;

    switch (id) {
    case INTR_LEN:
    case INTR_ICHAR:
        if (argc != 1) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' expects 1 argument, got %u",
                     fn_pool_str(cs, sym->name_off), argc);
            return 0;
        }
        if (cs->nodes[first_arg].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires CHARACTER argument",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        return 1;
    case INTR_INDEX:
        if (argc != 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic 'INDEX' expects 2 arguments, got %u", argc);
            return 0;
        }
        if (cs->nodes[first_arg].type != TY_CHAR ||
            cs->nodes[cs->nodes[first_arg].c].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic 'INDEX' requires CHARACTER arguments");
            return 0;
        }
        return 1;
    case INTR_REAL:
    case INTR_FLOAT:
    case INTR_IFIX:
    case INTR_ABS:
    case INTR_SQRT:
    case INTR_INT:
        if (argc != 1) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' expects 1 argument, got %u",
                     fn_pool_str(cs, sym->name_off), argc);
            return 0;
        }
        if (!is_num_type(cs->nodes[first_arg].type)) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires numeric argument",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        return 1;
    case INTR_AMOD:
        if (argc != 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic 'AMOD' expects 2 arguments, got %u", argc);
            return 0;
        }
        if (!is_num_type(cs->nodes[first_arg].type) ||
            !is_num_type(cs->nodes[cs->nodes[first_arg].c].type)) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic 'AMOD' requires numeric arguments");
            return 0;
        }
        return 1;
    case INTR_CHAR:
    case INTR_IABS:
        if (argc != 1) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' expects 1 argument, got %u",
                     fn_pool_str(cs, sym->name_off), argc);
            return 0;
        }
        break;
    case INTR_MOD:
    case INTR_ISIGN:
    case INTR_IDIM:
        if (argc != 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' expects 2 arguments, got %u",
                     fn_pool_str(cs, sym->name_off), argc);
            return 0;
        }
        break;
    case INTR_MIN0:
    case INTR_MAX0:
        if (argc < 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires at least 2 arguments",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        break;
    case INTR_NINT:
    case INTR_SIN:
    case INTR_COS:
    case INTR_TAN:
    case INTR_EXP:
    case INTR_LOG:
    case INTR_LOG10:
    case INTR_ATAN:
        if (argc != 1) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' expects 1 argument, got %u",
                     fn_pool_str(cs, sym->name_off), argc);
            return 0;
        }
        if (cs->nodes[first_arg].type != TY_REAL32) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires REAL argument",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        return 1;
    case INTR_ATAN2: {
        int16_t a2 = (argc >= 2) ? cs->nodes[first_arg].c : -1;
        if (argc != 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic 'ATAN2' expects 2 arguments, got %u", argc);
            return 0;
        }
        if (cs->nodes[first_arg].type != TY_REAL32 ||
            a2 < 0 || cs->nodes[a2].type != TY_REAL32) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic 'ATAN2' requires REAL arguments");
            return 0;
        }
        return 1;
    }
    case INTR_SIGN:
    case INTR_DIM: {
        int16_t a2 = (argc >= 2) ? cs->nodes[first_arg].c : -1;
        FnType t1, t2;
        int i1, i2;
        if (argc != 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' expects 2 arguments, got %u",
                     fn_pool_str(cs, sym->name_off), argc);
            return 0;
        }
        t1 = cs->nodes[first_arg].type;
        t2 = (a2 >= 0) ? cs->nodes[a2].type : TY_VOID;
        if (!is_num_type(t1) || !is_num_type(t2)) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires numeric arguments",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        i1 = (t1 == TY_INT16 || t1 == TY_INT32);
        i2 = (t2 == TY_INT16 || t2 == TY_INT32);
        if (i1 != i2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires arguments of the same type",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        return 1;
    }
    case INTR_AMIN1:
    case INTR_AMAX1: {
        int16_t it = first_arg;
        if (argc < 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires at least 2 arguments",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        while (it >= 0) {
            if (cs->nodes[it].type != TY_REAL32) {
                fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires REAL arguments",
                         fn_pool_str(cs, sym->name_off));
                return 0;
            }
            it = cs->nodes[it].c;
        }
        return 1;
    }
    case INTR_MIN:
    case INTR_MAX: {
        int16_t it = first_arg;
        int first_is_int;
        if (argc < 2) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires at least 2 arguments",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        if (!is_num_type(cs->nodes[first_arg].type)) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires numeric arguments",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        first_is_int = (cs->nodes[first_arg].type == TY_INT16 ||
                        cs->nodes[first_arg].type == TY_INT32);
        while (it >= 0) {
            FnType t = cs->nodes[it].type;
            int cur_is_int = (t == TY_INT16 || t == TY_INT32);
            if (!is_num_type(t) || cur_is_int != first_is_int) {
                fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires arguments of the same type",
                         fn_pool_str(cs, sym->name_off));
                return 0;
            }
            it = cs->nodes[it].c;
        }
        return 1;
    }
    default:
        break;
    }

    while (cur_arg >= 0) {
        if (cs->nodes[cur_arg].type != TY_INT16 && cs->nodes[cur_arg].type != TY_INT32) {
            fn_error(cs, DIAG_SEMA, line, "Intrinsic '%s' requires INTEGER arguments",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        cur_arg = cs->nodes[cur_arg].c;
    }
    return 1;
}

static FnType intrinsic_result_type(const CompilerState *cs, const Symbol *sym, int16_t first_arg) {
    IntrinsicId id = (IntrinsicId)sym->addr_or_off;
    if (first_arg >= 0) {
        FnType t1 = cs->nodes[first_arg].type;
        if (id == INTR_MIN || id == INTR_MAX || id == INTR_SIGN || id == INTR_DIM || id == INTR_ABS) {
            if (t1 == TY_INT16 || t1 == TY_INT32) {
                return TY_INT16;
            }
            return TY_REAL32;
        }
    }
    return sym->type;
}

/* Return 1 if '(' at lparen_pos has a top-level ':' before matching ')' */
static int has_top_level_colon(const CompilerState *cs, uint16_t lparen_pos) {
    uint16_t pos = (uint16_t)(lparen_pos + 1u);
    int depth = 0;
    while (pos < cs->tok_count && cs->toks[pos].kind != TOK_EOL) {
        TokenKind k = cs->toks[pos].kind;
        if (k == TOK_LPAREN) depth++;
        else if (k == TOK_RPAREN) {
            if (depth == 0) return 0;
            depth--;
        } else if (k == TOK_COLON && depth == 0) {
            return 1;
        }
        pos++;
    }
    return 0;
}

static uint16_t base_node_max_char_len(const CompilerState *cs, int16_t base_nd) {
    const AstNode *bn = &cs->nodes[base_nd];
    if (bn->kind == ND_STR) {
        return (uint16_t)strlen(fn_pool_str(cs, (uint16_t)bn->ival));
    }
    if (bn->kind == ND_VAR || bn->kind == ND_ARRAY_REF) {
        return cs->syms[bn->a].char_len; /* 0 = assumed length */
    }
    return 0;
}

static int16_t parse_optional_substr(CompilerState *cs, int16_t base_nd, uint16_t line) {
    int16_t lo_nd = -1, hi_nd = -1, snd;
    uint16_t max_len;
    if (cs->nodes[base_nd].type != TY_CHAR || cur(cs)->kind != TOK_LPAREN) {
        return base_nd;
    }
    max_len = base_node_max_char_len(cs, base_nd);
    advance(cs); /* '(' */
    if (cur(cs)->kind != TOK_COLON) {
        lo_nd = parse_expr(cs);
        if (lo_nd < 0) return -1;
        if (cs->nodes[lo_nd].type != TY_INT16) {
            fn_error(cs, DIAG_SEMA, line, "Substring start index must be INTEGER");
            return -1;
        }
    }
    if (!expect(cs, TOK_COLON, "':' in CHARACTER substring")) return -1;
    if (cur(cs)->kind != TOK_RPAREN) {
        hi_nd = parse_expr(cs);
        if (hi_nd < 0) return -1;
        if (cs->nodes[hi_nd].type != TY_INT16) {
            fn_error(cs, DIAG_SEMA, line, "Substring end index must be INTEGER");
            return -1;
        }
    }
    if (!expect(cs, TOK_RPAREN, "')' after CHARACTER substring")) return -1;

    if (lo_nd >= 0 && cs->nodes[lo_nd].kind == ND_INT) {
        int32_t lo_v = cs->nodes[lo_nd].ival;
        if (lo_v < 1 || (max_len > 0 && lo_v > (int32_t)max_len)) {
            fn_error(cs, DIAG_SEMA, line, "Substring start index %s out of bounds", fn_fmt_i32(lo_v));
            return -1;
        }
    }
    if (hi_nd >= 0 && cs->nodes[hi_nd].kind == ND_INT) {
        int32_t hi_v = cs->nodes[hi_nd].ival;
        if (hi_v < 1 || (max_len > 0 && hi_v > (int32_t)max_len)) {
            fn_error(cs, DIAG_SEMA, line, "Substring end index %s out of bounds", fn_fmt_i32(hi_v));
            return -1;
        }
    }
    if (lo_nd >= 0 && hi_nd >= 0 &&
        cs->nodes[lo_nd].kind == ND_INT && cs->nodes[hi_nd].kind == ND_INT &&
        cs->nodes[lo_nd].ival > cs->nodes[hi_nd].ival) {
        fn_error(cs, DIAG_SEMA, line, "Substring start exceeds end in FORTRAN 77");
        return -1;
    }

    snd = ast_new(cs, ND_SUBSTR, TY_CHAR, line);
    if (snd < 0) return -1;
    cs->nodes[snd].op = base_nd;
    cs->nodes[snd].a = lo_nd;
    cs->nodes[snd].b = hi_nd;
    return snd;
}

static int16_t parse_primary(CompilerState *cs) {
    const Token *t = cur(cs);
    uint16_t line = t->line;

    if (match(cs, TOK_INT)) {
        FnType ity = (t->ival < -32768L || t->ival > 32767L) ? TY_INT32 : TY_INT16;
        int16_t nd = ast_new(cs, ND_INT, ity, line);
        if (nd < 0) return -1;
        cs->nodes[nd].ival = t->ival;
        return nd;
    }
    if (cur(cs)->kind == TOK_STRING) {
        int16_t nd = ast_new(cs, ND_STR, TY_CHAR, line);
        if (nd < 0) return -1;
        cs->nodes[nd].ival = cur(cs)->str_off;
        advance(cs);
        return nd;
    }
    if (match(cs, TOK_REAL)) {
        uint32_t fbits = fn_parse_real32_bits(fn_pool_str(cs, t->str_off), 0);
        int16_t nd = ast_new(cs, ND_REAL, TY_REAL32, line);
        if (nd < 0) return -1;
        cs->nodes[nd].ival = (int32_t)fbits;
        return nd;
    }
    if (match(cs, TOK_TRUE) || match(cs, TOK_FALSE)) {
        int16_t nd = ast_new(cs, ND_BOOL, TY_LOGICAL16, line);
        if (nd < 0) return -1;
        cs->nodes[nd].ival = (t->kind == TOK_TRUE) ? 1 : 0;
        return nd;
    }
    if (match(cs, TOK_LPAREN)) {
        int16_t inner = parse_logical_expr(cs);
        if (inner < 0) return -1;
        if (!expect(cs, TOK_RPAREN, "')'")) return -1;
        return inner;
    }
    if (cur(cs)->kind == KW_REAL && peek(cs, 1)->kind == TOK_LPAREN) {
        int16_t sidx = sym_find(cs, "REAL");
        int16_t arg, nd;
        advance(cs);
        if (!match(cs, TOK_LPAREN)) return -1;
        arg = parse_logical_expr(cs);
        if (arg < 0) return -1;
        if (!expect(cs, TOK_RPAREN, "')'")) return -1;
        if (sidx < 0) {
            sidx = sym_declare(cs, "REAL", TY_REAL32, SC_INTRINSIC, 0, line);
            if (sidx < 0) return -1;
        }
        if (!validate_intrinsic_call(cs, &cs->syms[sidx], arg, 1, line)) return -1;
        nd = ast_new(cs, ND_CALL_EXPR, TY_REAL32, line);
        if (nd < 0) return -1;
        cs->nodes[nd].a = sidx;
        cs->nodes[nd].b = arg;
        return nd;
    }
    if (cur(cs)->kind == TOK_IDENT) {
        const char *name = fn_pool_str(cs, cur(cs)->str_off);
        int16_t sidx;
        advance(cs);

        /* Array subscript reference OR FUNCTION call: NAME(...) */
        /* Scalar CHARACTER substring: S([lo]:[hi]) */
        if (cur(cs)->kind == TOK_LPAREN && has_top_level_colon(cs, cs->tok_pos)) {
            int16_t vnd;
            sidx = sym_resolve_var(cs, name, line);
            if (sidx < 0) return -1;
            if (cs->syms[sidx].type != TY_CHAR || cs->syms[sidx].ndim > 0 ||
                cs->syms[sidx].sclass == SC_EXTERNAL || cs->syms[sidx].sclass == SC_INTRINSIC) {
                fn_error(cs, DIAG_SEMA, line,
                         "Substring notation '(i:j)' requires scalar CHARACTER variable ('%s')", name);
                return -1;
            }
            if (cs->syms[sidx].sclass == SC_PARAM_CONST) {
                vnd = ast_new(cs, ND_STR, TY_CHAR, line);
                if (vnd < 0) return -1;
                cs->nodes[vnd].ival = cs->syms[sidx].const_str_off;
            } else {
                vnd = ast_new(cs, ND_VAR, TY_CHAR, line);
                if (vnd < 0) return -1;
                cs->nodes[vnd].a = sidx;
            }
            return parse_optional_substr(cs, vnd, line);
        }

        if (match(cs, TOK_LPAREN)) {
            uint8_t argc = 0;
            int16_t first_arg = -1;
            int16_t prev_arg = -1;

            if (!match(cs, TOK_RPAREN)) {
                do {
                    int16_t arg = parse_logical_expr(cs);
                    if (arg < 0) return -1;
                    if (first_arg < 0) first_arg = arg;
                    else cs->nodes[prev_arg].c = arg;
                    prev_arg = arg;
                    argc++;
                } while (match(cs, TOK_COMMA));
                if (!expect(cs, TOK_RPAREN, "')' after argument/subscript list")) return -1;
            }

            sidx = sym_find(cs, name);
            if (sidx >= 0 && cs->syms[sidx].ndim > 0) {
                int16_t nd, sub_it;
                if (argc != cs->syms[sidx].ndim) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Array '%s' expects %u subscripts, got %u",
                             name, cs->syms[sidx].ndim, argc);
                    return -1;
                }
                for (sub_it = first_arg; sub_it >= 0; sub_it = cs->nodes[sub_it].c) {
                    if (cs->nodes[sub_it].type != TY_INT16) {
                        fn_error(cs, DIAG_SEMA, line, "Array subscript must be INTEGER");
                        return -1;
                    }
                }
                cs->syms[sidx].used = 1;
                nd = ast_new(cs, ND_ARRAY_REF, cs->syms[sidx].type, line);
                if (nd < 0) return -1;
                cs->nodes[nd].a = sidx;
                cs->nodes[nd].b = first_arg;
                cs->nodes[nd].ival = argc;
                return parse_optional_substr(cs, nd, line);
            }

            if (sidx >= 0 && cs->syms[sidx].sclass == SC_RETVAL) {
                fn_error(cs, DIAG_SEMA, line,
                         "Recursive call to FUNCTION '%s' is illegal in FORTRAN 77", name);
                return -1;
            }

            if (sidx < 0) {
                FnType imp = sym_implicit_type(cs, name);
                sidx = sym_declare(cs, name, imp, SC_EXTERNAL, 0, line);
                if (sidx < 0) return -1;
            } else if (cs->syms[sidx].sclass == SC_UNKNOWN) {
                cs->syms[sidx].sclass = SC_EXTERNAL;
            } else if (cs->syms[sidx].sclass != SC_EXTERNAL && cs->syms[sidx].sclass != SC_INTRINSIC) {
                fn_error(cs, DIAG_SEMA, line, "'%s' is neither an array nor a function", name);
                return -1;
            }


            if (cs->syms[sidx].sclass == SC_INTRINSIC) {
                if (!validate_intrinsic_call(cs, &cs->syms[sidx], first_arg, argc, line)) {
                    return -1;
                }
            } else {
                int16_t gidx = glob_get_or_add(cs, name, GLOB_FUNC, line);
                GlobalSym *g;
                if (gidx < 0) return -1;
                g = &cs->globals[gidx];
                if (g->has_arity && g->arity != argc) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Function '%s' expects %u args, got %u", name, g->arity, argc);
                    return -1;
                }
                g->arity = argc;
                g->has_arity = 1;
                if (g->ret_type == TY_VOID) {
                    g->ret_type = cs->syms[sidx].type;
                    if (cs->syms[sidx].type == TY_CHAR) {
                        g->ret_char_len = cs->syms[sidx].char_len;
                    }
                } else if (g->ret_type != cs->syms[sidx].type) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Function '%s' return type mismatch (%s vs %s)",
                             name, fn_type_name(cs->syms[sidx].type), fn_type_name(g->ret_type));
                    return -1;
                } else if (cs->syms[sidx].type == TY_CHAR &&
                           g->ret_char_len != 0 && cs->syms[sidx].char_len != 0 &&
                           g->ret_char_len != cs->syms[sidx].char_len) {
                    fn_error(cs, DIAG_SEMA, line,
                             "CHARACTER Function '%s' return length mismatch", name);
                    return -1;
                }
            }

            {
                FnType rty = (cs->syms[sidx].sclass == SC_INTRINSIC)
                    ? intrinsic_result_type(cs, &cs->syms[sidx], first_arg)
                    : cs->syms[sidx].type;
                int16_t nd = ast_new(cs, ND_CALL_EXPR, rty, line);
                if (nd < 0) return -1;
                cs->nodes[nd].a = sidx;
                cs->nodes[nd].b = first_arg;
                cs->nodes[nd].ival = argc;
                return nd;
            }
        }

        /* Bare identifier: scalar variable, PARAMETER constant, or FUNCTION return variable */
        sidx = sym_resolve_var(cs, name, line);
        if (sidx < 0) return -1;
        if (cs->syms[sidx].ndim > 0) {
            fn_error(cs, DIAG_SEMA, line, "Array '%s' used without subscripts in expression", name);
            return -1;
        }
        if (cs->syms[sidx].sclass == SC_EXTERNAL) {
            fn_error(cs, DIAG_SEMA, line, "External procedure '%s' missing argument list '()'", name);
            return -1;
        }
        if (cs->syms[sidx].sclass == SC_PARAM_CONST) {
            if (cs->syms[sidx].type == TY_CHAR) {
                int16_t nd = ast_new(cs, ND_STR, TY_CHAR, line);
                if (nd < 0) return -1;
                cs->nodes[nd].ival = cs->syms[sidx].const_str_off;
                return nd;
            }
            if (cs->syms[sidx].type == TY_REAL32) {
                int16_t nd = ast_new(cs, ND_REAL, TY_REAL32, line);
                if (nd < 0) return -1;
                cs->nodes[nd].ival = cs->syms[sidx].const_val;
                return nd;
            }
            {
                int16_t nd = ast_new(cs, ND_INT, cs->syms[sidx].type, line);
                if (nd < 0) return -1;
                cs->nodes[nd].ival = cs->syms[sidx].const_val;
                return nd;
            }
        }
        {
            int16_t nd = ast_new(cs, ND_VAR, cs->syms[sidx].type, line);
            if (nd < 0) return -1;
            cs->nodes[nd].a = sidx;
            return nd;
        }
    }

    fn_error(cs, DIAG_SYNTAX, line, "Expected operand in expression");
    return -1;
}

static int16_t parse_power(CompilerState *cs) {
    int16_t lhs = parse_primary(cs);
    if (lhs < 0) return -1;
    if (cur(cs)->kind == TOK_POW) {
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_power(cs);
        if (rhs < 0) return -1;
        if (!is_num_type(cs->nodes[lhs].type) || !is_num_type(cs->nodes[rhs].type)) {
            fn_error(cs, DIAG_SEMA, line, "'**' requires numeric operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, promote_num_type(cs->nodes[lhs].type, cs->nodes[rhs].type), line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = TOK_POW;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        return nd;
    }
    return lhs;
}

static int16_t parse_unary(CompilerState *cs) {
    if (cur(cs)->kind == TOK_PLUS || cur(cs)->kind == TOK_MINUS) {
        TokenKind op = cur(cs)->kind;
        uint16_t line = cur(cs)->line;
        int16_t sub, nd;
        /* Handle -32768 minimum signed 16-bit integer cleanly */
        if (op == TOK_MINUS && peek(cs, 1)->kind == TOK_INT && peek(cs, 1)->ival == 32768L &&
            peek(cs, 2)->kind != TOK_POW) {
            advance(cs);
            advance(cs);
            nd = ast_new(cs, ND_INT, TY_INT16, line);
            if (nd < 0) return -1;
            cs->nodes[nd].ival = -32768L;
            return nd;
        }
        advance(cs);
        sub = parse_unary(cs);
        if (sub < 0) return -1;
        if (!is_num_type(cs->nodes[sub].type)) {
            fn_error(cs, DIAG_SEMA, line, "Unary +/- requires numeric operand");
            return -1;
        }
        if (op == TOK_PLUS) return sub;
        nd = ast_new(cs, ND_UNOP, cs->nodes[sub].type, line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = TOK_MINUS;
        cs->nodes[nd].a = sub;
        return nd;
    }
    return parse_power(cs);
}

static int16_t parse_term(CompilerState *cs) {
    int16_t lhs = parse_unary(cs);
    if (lhs < 0) return -1;
    while (cur(cs)->kind == TOK_STAR || cur(cs)->kind == TOK_SLASH) {
        TokenKind op = cur(cs)->kind;
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_unary(cs);
        if (rhs < 0) return -1;
        if (!is_num_type(cs->nodes[lhs].type) || !is_num_type(cs->nodes[rhs].type)) {
            fn_error(cs, DIAG_SEMA, line, "Arithmetic '*' / '/' requires numeric operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, promote_num_type(cs->nodes[lhs].type, cs->nodes[rhs].type), line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = op;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        lhs = nd;
    }
    return lhs;
}

static int16_t parse_expr(CompilerState *cs) {
    int16_t lhs = parse_term(cs);
    if (lhs < 0) return -1;
    while (cur(cs)->kind == TOK_PLUS || cur(cs)->kind == TOK_MINUS) {
        TokenKind op = cur(cs)->kind;
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_term(cs);
        if (rhs < 0) return -1;
        if (!is_num_type(cs->nodes[lhs].type) || !is_num_type(cs->nodes[rhs].type)) {
            fn_error(cs, DIAG_SEMA, line, "Arithmetic '+' / '-' requires numeric operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, promote_num_type(cs->nodes[lhs].type, cs->nodes[rhs].type), line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = op;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        lhs = nd;
    }
    return lhs;
}

static int16_t parse_char_expr(CompilerState *cs) {
    int16_t lhs = parse_expr(cs);
    if (lhs < 0) return -1;
    while (cur(cs)->kind == TOK_CONCAT) {
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_expr(cs);
        if (rhs < 0) return -1;
        if (cs->nodes[lhs].type != TY_CHAR || cs->nodes[rhs].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, line, "'//' concatenation requires CHARACTER operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, TY_CHAR, line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = TOK_CONCAT;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        lhs = nd;
    }
    return lhs;
}

static int is_relop(TokenKind k) {
    return (k >= TOK_EQ && k <= TOK_GE);
}

static int16_t parse_log_factor(CompilerState *cs) {
    if (cur(cs)->kind == TOK_NOT) {
        uint16_t line = cur(cs)->line;
        int16_t sub, nd;
        advance(cs);
        sub = parse_log_factor(cs);
        if (sub < 0) return -1;
        if (cs->nodes[sub].type != TY_LOGICAL16) {
            fn_error(cs, DIAG_SEMA, line, ".NOT. requires LOGICAL operand");
            return -1;
        }
        nd = ast_new(cs, ND_UNOP, TY_LOGICAL16, line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = TOK_NOT;
        cs->nodes[nd].a = sub;
        return nd;
    }

    {
        int16_t lhs = parse_char_expr(cs);
        if (lhs < 0) return -1;
        if (is_relop(cur(cs)->kind)) {
            TokenKind op = cur(cs)->kind;
            uint16_t line = cur(cs)->line;
            int16_t rhs, nd;
            advance(cs);
            rhs = parse_char_expr(cs);
            if (rhs < 0) return -1;
            if (!((is_num_type(cs->nodes[lhs].type) && is_num_type(cs->nodes[rhs].type)) ||
                  (cs->nodes[lhs].type == TY_CHAR  && cs->nodes[rhs].type == TY_CHAR))) {
                fn_error(cs, DIAG_SEMA, line,
                         "Relational operator requires matching numeric or CHARACTER operands");
                return -1;
            }
            nd = ast_new(cs, ND_BINOP, TY_LOGICAL16, line);
            if (nd < 0) return -1;
            cs->nodes[nd].op = op;
            cs->nodes[nd].a = lhs;
            cs->nodes[nd].b = rhs;
            return nd;
        }
        return lhs;
    }
}

static int16_t parse_log_term(CompilerState *cs) {
    int16_t lhs = parse_log_factor(cs);
    if (lhs < 0) return -1;
    while (cur(cs)->kind == TOK_AND) {
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_log_factor(cs);
        if (rhs < 0) return -1;
        if (cs->nodes[lhs].type != TY_LOGICAL16 || cs->nodes[rhs].type != TY_LOGICAL16) {
            fn_error(cs, DIAG_SEMA, line, ".AND. requires LOGICAL operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, TY_LOGICAL16, line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = TOK_AND;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        lhs = nd;
    }
    return lhs;
}

static int16_t parse_log_disj(CompilerState *cs) {
    int16_t lhs = parse_log_term(cs);
    if (lhs < 0) return -1;
    while (cur(cs)->kind == TOK_OR) {
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_log_term(cs);
        if (rhs < 0) return -1;
        if (cs->nodes[lhs].type != TY_LOGICAL16 || cs->nodes[rhs].type != TY_LOGICAL16) {
            fn_error(cs, DIAG_SEMA, line, ".OR. requires LOGICAL operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, TY_LOGICAL16, line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = TOK_OR;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        lhs = nd;
    }
    return lhs;
}

static int16_t parse_logical_expr(CompilerState *cs) {
    int16_t lhs = parse_log_disj(cs);
    if (lhs < 0) return -1;
    while (cur(cs)->kind == TOK_EQV || cur(cs)->kind == TOK_NEQV) {
        TokenKind op = cur(cs)->kind;
        uint16_t line = cur(cs)->line;
        int16_t rhs, nd;
        advance(cs);
        rhs = parse_log_disj(cs);
        if (rhs < 0) return -1;
        if (cs->nodes[lhs].type != TY_LOGICAL16 || cs->nodes[rhs].type != TY_LOGICAL16) {
            fn_error(cs, DIAG_SEMA, line, ".EQV. / .NEQV. requires LOGICAL operands");
            return -1;
        }
        nd = ast_new(cs, ND_BINOP, TY_LOGICAL16, line);
        if (nd < 0) return -1;
        cs->nodes[nd].op = op;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        lhs = nd;
    }
    return lhs;
}

static int is_active_do_var(const CompilerState *cs, int16_t sidx) {
    uint8_t i;
    for (i = 0; i < cs->ctrl_depth; i++) {
        if (cs->ctrl_stack[i].kind == CTRL_DO && cs->ctrl_stack[i].var_sym == sidx) {
            return 1;
        }
    }
    return 0;
}

static int16_t parse_lvalue(CompilerState *cs) {
    uint16_t line = cur(cs)->line;
    const char *name;
    int16_t sidx;

    if (cur(cs)->kind != TOK_IDENT) {
        fn_error(cs, DIAG_SYNTAX, line, "Expected variable or array name");
        return -1;
    }
    name = fn_pool_str(cs, cur(cs)->str_off);
    advance(cs);

    sidx = sym_resolve_var(cs, name, line);
    if (sidx < 0) return -1;

    if (cs->syms[sidx].sclass == SC_PARAM_CONST ||
        cs->syms[sidx].sclass == SC_EXTERNAL ||
        cs->syms[sidx].sclass == SC_INTRINSIC) {
        fn_error(cs, DIAG_SEMA, line, "Cannot assign to constant or procedure '%s'", name);
        return -1;
    }

    if (cs->syms[sidx].ndim == 0 && cs->syms[sidx].type == TY_CHAR && cur(cs)->kind == TOK_LPAREN) {
        int16_t vnd = ast_new(cs, ND_VAR, TY_CHAR, line);
        if (vnd < 0) return -1;
        cs->nodes[vnd].a = sidx;
        return parse_optional_substr(cs, vnd, line);
    }

    if (match(cs, TOK_LPAREN)) {
        uint8_t argc = 0;
        int16_t first_sub = -1, prev_sub = -1, nd;
        if (cs->syms[sidx].ndim == 0) {
            fn_error(cs, DIAG_SEMA, line, "'%s' is not an array (statement functions unsupported)", name);
            return -1;
        }
        do {
            int16_t sub = parse_expr(cs);
            if (sub < 0) return -1;
            if (cs->nodes[sub].type != TY_INT16) {
                fn_error(cs, DIAG_SEMA, line, "Array subscript must be INTEGER");
                return -1;
            }
            if (first_sub < 0) first_sub = sub;
            else cs->nodes[prev_sub].c = sub;
            prev_sub = sub;
            argc++;
        } while (match(cs, TOK_COMMA));

        if (!expect(cs, TOK_RPAREN, "')' after array subscripts")) return -1;
        if (argc != cs->syms[sidx].ndim) {
            fn_error(cs, DIAG_SEMA, line, "Array '%s' expects %u subscripts, got %u",
                     name, cs->syms[sidx].ndim, argc);
            return -1;
        }
        nd = ast_new(cs, ND_ARRAY_REF, cs->syms[sidx].type, line);
        if (nd < 0) return -1;
        cs->nodes[nd].a = sidx;
        cs->nodes[nd].b = first_sub;
        cs->nodes[nd].ival = argc;
        return parse_optional_substr(cs, nd, line);
    }

    if (cs->syms[sidx].ndim > 0) {
        fn_error(cs, DIAG_SEMA, line, "Array '%s' requires subscripts", name);
        return -1;
    }
    if (is_active_do_var(cs, sidx)) {
        fn_error(cs, DIAG_SEMA, line,
                 "Cannot modify active DO loop variable '%s' inside loop body", name);
        return -1;
    }

    {
        int16_t nd = ast_new(cs, ND_VAR, cs->syms[sidx].type, line);
        if (nd < 0) return -1;
        cs->nodes[nd].a = sidx;
        return nd;
    }
}

/* =========================================================================
 * Phase 4B: Zero-Allocation Character-Level FORMAT Bytecode Compiler
 * ========================================================================= */

static int fmt_emit(CompilerState *cs, uint8_t b, uint16_t line) {
    if (cs->fmt_bc_used >= FN_FMT_BUF_SZ) {
        fn_error(cs, DIAG_LIMIT, line, "FORMAT bytecode buffer full (%u bytes)", FN_FMT_BUF_SZ);
        return 0;
    }
    cs->fmt_bc[cs->fmt_bc_used++] = b;
    return 1;
}

static void fmt_skip_ws(const char **pp) {
    while (**pp == ' ' || **pp == '\t') (*pp)++;
}

static int fmt_parse_uint(const char **pp, int *out_val) {
    int v = 0;
    int any = 0;
    fmt_skip_ws(pp);
    while (**pp >= '0' && **pp <= '9') {
        v = v * 10 + (**pp - '0');
        if (v > 9999) v = 9999;
        (*pp)++;
        any = 1;
    }
    *out_val = v;
    return any;
}

static int parse_fmt_group(CompilerState *cs, const char **pp, int depth,
                           uint16_t start_bc, uint16_t *revert_off, uint16_t line) {
    while (1) {
        int rep = 1;
        int has_rep = 0;
        char c;

        fmt_skip_ws(pp);
        c = **pp;
        if (c == '\0' || c == ')') {
            break;
        }
        if (c == ',') {
            (*pp)++;
            continue;
        }
        if (c == '/') {
            (*pp)++;
            if (!fmt_emit(cs, FMT_OP_SLASH, line)) return 0;
            continue;
        }
        if (c == '\'') {
            uint16_t len_patch;
            uint16_t slen = 0;
            (*pp)++;
            if (!fmt_emit(cs, FMT_OP_LIT, line)) return 0;
            len_patch = cs->fmt_bc_used;
            if (!fmt_emit(cs, 0, line)) return 0;
            while (**pp) {
                if (**pp == '\'') {
                    if ((*pp)[1] == '\'') {
                        if (slen < 250 && !fmt_emit(cs, (uint8_t)'\'', line)) return 0;
                        if (slen < 250) slen++;
                        (*pp) += 2;
                        continue;
                    }
                    break;
                }
                if (slen < 250) {
                    if (!fmt_emit(cs, (uint8_t)**pp, line)) return 0;
                    slen++;
                }
                (*pp)++;
            }
            if (**pp != '\'') {
                fn_error(cs, DIAG_SYNTAX, line, "Unterminated string literal in FORMAT");
                return 0;
            }
            (*pp)++;
            cs->fmt_bc[len_patch] = (uint8_t)slen;
            continue;
        }

        if (c >= '0' && c <= '9') {
            fmt_parse_uint(pp, &rep);
            if (rep < 1 || rep > 250) {
                fn_error(cs, DIAG_SEMA, line, "FORMAT repeat/width count %s out of range (1..250)",
                         fn_fmt_i32(rep));
                return 0;
            }
            /* Check immediately for nH... Hollerith (spaces inside nH ARE significant!) */
            if (**pp == 'H' || **pp == 'h') {
                int k;
                (*pp)++;
                if (!fmt_emit(cs, FMT_OP_LIT, line)) return 0;
                if (!fmt_emit(cs, (uint8_t)rep, line)) return 0;
                for (k = 0; k < rep; k++) {
                    if (**pp == '\0') {
                        fn_error(cs, DIAG_SYNTAX, line, "Short Hollerith constant in FORMAT");
                        return 0;
                    }
                    if (!fmt_emit(cs, (uint8_t)**pp, line)) return 0;
                    (*pp)++;
                }
                continue;
            }
            has_rep = 1;
            fmt_skip_ws(pp);
            c = **pp;
        }

        if (c == '/') {
            int r;
            (*pp)++;
            for (r = 0; r < rep; r++) {
                if (!fmt_emit(cs, FMT_OP_SLASH, line)) return 0;
            }
            continue;
        }

        if (c == '(') {
            uint16_t grp_patch, body_start, body_end;
            if (depth >= 2) {
                fn_error(cs, DIAG_UNSUPPORTED, line, "FORMAT parentheses nesting exceeds 2 levels");
                return 0;
            }
            if (depth == 0) {
                *revert_off = (uint16_t)(cs->fmt_bc_used - start_bc);
            }
            (*pp)++;
            if (!fmt_emit(cs, FMT_OP_GRP_START, line)) return 0;
            if (!fmt_emit(cs, (uint8_t)rep, line)) return 0;
            grp_patch = cs->fmt_bc_used;
            if (!fmt_emit(cs, 0, line) || !fmt_emit(cs, 0, line)) return 0;
            body_start = cs->fmt_bc_used;
            if (!parse_fmt_group(cs, pp, depth + 1, start_bc, revert_off, line)) return 0;
            fmt_skip_ws(pp);
            if (**pp != ')') {
                fn_error(cs, DIAG_SYNTAX, line, "Expected ')' closing FORMAT group");
                return 0;
            }
            (*pp)++;
            if (!fmt_emit(cs, FMT_OP_GRP_END, line)) return 0;
            body_end = cs->fmt_bc_used;
            cs->fmt_bc[grp_patch]     = (uint8_t)((body_end - body_start) & 0xFFu);
            cs->fmt_bc[grp_patch + 1] = (uint8_t)(((body_end - body_start) >> 8) & 0xFFu);
            continue;
        }

        if (c >= 'a' && c <= 'z') {
            c = (char)(c - 'a' + 'A');
        }

        if (c == 'X') {
            (*pp)++;
            if (!fmt_emit(cs, FMT_OP_X, line)) return 0;
            if (!fmt_emit(cs, (uint8_t)rep, line)) return 0;
            continue;
        }

        if (c == 'I') {
            int w = 0, m = 255, r;
            (*pp)++;
            if (!fmt_parse_uint(pp, &w) || w < 1 || w > 250) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected field width 1..250 after 'I' in FORMAT");
                return 0;
            }
            fmt_skip_ws(pp);
            if (**pp == '.') {
                (*pp)++;
                if (!fmt_parse_uint(pp, &m) || m < 0 || m > w) {
                    fn_error(cs, DIAG_SEMA, line, "Invalid minimum digits '.m' in Iw.m FORMAT");
                    return 0;
                }
            }
            for (r = 0; r < rep; r++) {
                if (!fmt_emit(cs, FMT_OP_I, line) ||
                    !fmt_emit(cs, (uint8_t)w, line) ||
                    !fmt_emit(cs, (uint8_t)m, line)) {
                    return 0;
                }
            }
            continue;
        }

        if (c == 'A') {
            int w = 0, r;
            (*pp)++;
            fmt_skip_ws(pp);
            if (**pp >= '0' && **pp <= '9') {
                fmt_parse_uint(pp, &w);
                if (w < 1 || w > 250) {
                    fn_error(cs, DIAG_SEMA, line, "Invalid field width after 'A' in FORMAT");
                    return 0;
                }
            }
            for (r = 0; r < rep; r++) {
                if (!fmt_emit(cs, FMT_OP_A, line) || !fmt_emit(cs, (uint8_t)w, line)) {
                    return 0;
                }
            }
            continue;
        }

        if (c == 'F') {
            int w = 0, d = 0, r;
            (*pp)++;
            if (!fmt_parse_uint(pp, &w) || w < 1 || w > 250) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected field width after 'F' in FORMAT (e.g. F8.2)");
                return 0;
            }
            fmt_skip_ws(pp);
            if (**pp != '.') {
                fn_error(cs, DIAG_SYNTAX, line, "Expected '.d' decimal count in Fw.d FORMAT");
                return 0;
            }
            (*pp)++;
            if (!fmt_parse_uint(pp, &d) || d < 0 || d >= w) {
                fn_error(cs, DIAG_SEMA, line, "Invalid decimal count '.d' in Fw.d FORMAT");
                return 0;
            }
            for (r = 0; r < rep; r++) {
                if (!fmt_emit(cs, FMT_OP_F, line) ||
                    !fmt_emit(cs, (uint8_t)w, line) ||
                    !fmt_emit(cs, (uint8_t)d, line)) {
                    return 0;
                }
            }
            continue;
        }

        if (c == 'E') {
            int w = 0, d = 0, r;
            (*pp)++;
            if (!fmt_parse_uint(pp, &w) || w < 1 || w > 250) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected field width after 'E' in FORMAT (e.g. E12.4)");
                return 0;
            }
            fmt_skip_ws(pp);
            if (**pp != '.') {
                fn_error(cs, DIAG_SYNTAX, line, "Expected '.d' decimal count in Ew.d FORMAT");
                return 0;
            }
            (*pp)++;
            if (!fmt_parse_uint(pp, &d) || d < 0 || d >= w) {
                fn_error(cs, DIAG_SEMA, line, "Invalid decimal count '.d' in Ew.d FORMAT");
                return 0;
            }
            fmt_skip_ws(pp);
            if (**pp == 'E' || **pp == 'e') {
                int e = 0;
                (*pp)++;
                if (!fmt_parse_uint(pp, &e) || e < 1 || e > 4) {
                    fn_error(cs, DIAG_SEMA, line, "Invalid exponent width in Ew.dEe FORMAT");
                    return 0;
                }
            }
            for (r = 0; r < rep; r++) {
                if (!fmt_emit(cs, FMT_OP_E, line) ||
                    !fmt_emit(cs, (uint8_t)w, line) ||
                    !fmt_emit(cs, (uint8_t)d, line)) {
                    return 0;
                }
            }
            continue;
        }

        if (c == 'L') {
            int w = 0, r;
            (*pp)++;
            if (!fmt_parse_uint(pp, &w) || w < 1 || w > 250) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected field width 1..250 after 'L' in FORMAT");
                return 0;
            }
            for (r = 0; r < rep; r++) {
                if (!fmt_emit(cs, FMT_OP_L, line) || !fmt_emit(cs, (uint8_t)w, line)) {
                    return 0;
                }
            }
            continue;
        }

        if (c == 'T') {
            uint8_t top = FMT_OP_T;
            int n = 0;
            (*pp)++;
            fmt_skip_ws(pp);
            if (**pp == 'L' || **pp == 'l') {
                top = FMT_OP_TL;
                (*pp)++;
            } else if (**pp == 'R' || **pp == 'r') {
                top = FMT_OP_TR;
                (*pp)++;
            }
            if (!fmt_parse_uint(pp, &n) || n < 1 || n > 250) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected column count 1..250 after 'T/TL/TR' in FORMAT");
                return 0;
            }
            if (!fmt_emit(cs, top, line) || !fmt_emit(cs, (uint8_t)n, line)) {
                return 0;
            }
            continue;
        }

        if (c == 'D' || c == 'G' || c == 'S' || c == 'P' || c == 'B') {
            fn_error(cs, DIAG_UNSUPPORTED, line,
                     "FORMAT edit descriptor '%c' deferred to Phase 4C", c);
            return 0;
        }

        (void)has_rep;
        fn_error(cs, DIAG_SYNTAX, line, "Invalid edit descriptor near '%c' in FORMAT", c ? c : '?');
        return 0;
    }
    return 1;
}

static int compile_format_spec(CompilerState *cs, const char *spec, uint32_t label_num,
                               uint16_t line, int16_t *out_fmt_idx) {
    const char *p = spec;
    uint16_t start_bc = cs->fmt_bc_used;
    uint16_t revert_off = 0;
    FormatEntry *fe;

    fmt_skip_ws(&p);
    if (*p != '(') {
        fn_error(cs, DIAG_SYNTAX, line, "FORMAT specification must begin with '('");
        return 0;
    }
    p++;
    if (!parse_fmt_group(cs, &p, 0, start_bc, &revert_off, line)) {
        return 0;
    }
    fmt_skip_ws(&p);
    if (*p != ')') {
        fn_error(cs, DIAG_SYNTAX, line, "Expected closing ')' in FORMAT specification");
        return 0;
    }
    p++;
    fmt_skip_ws(&p);
    if (*p != '\0') {
        fn_error(cs, DIAG_SYNTAX, line, "Unexpected trailing characters after FORMAT ')'");
        return 0;
    }
    if (!fmt_emit(cs, FMT_OP_END, line)) return 0;

    if (cs->format_count >= FN_MAX_FORMATS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many FORMAT specifications in unit (max %u)", FN_MAX_FORMATS);
        return 0;
    }
    *out_fmt_idx = (int16_t)cs->format_count;
    fe = &cs->formats[cs->format_count++];
    fe->label_num = label_num;
    fe->bc_off = start_bc;
    fe->bc_len = (uint16_t)(cs->fmt_bc_used - start_bc);
    fe->revert_off = revert_off;
    fe->line = line;
    return 1;
}

/* Parse format specifier: '*' (op=0), label (op=1, ival=lbl), or string/CHAR PARAMETER (op=2, b=fidx) */
static int parse_io_fmt_spec(CompilerState *cs, int16_t *out_op, int16_t *out_b,
                             int32_t *out_ival, uint16_t line) {
    *out_op = 0;
    *out_b = -1;
    *out_ival = 0;

    if (match(cs, TOK_STAR)) {
        return 1;
    }
    if (cur(cs)->kind == TOK_INT && cur(cs)->ival > 0 && cur(cs)->ival <= 99999L) {
        uint32_t flbl = (uint32_t)cur(cs)->ival;
        advance(cs);
        if (!lbl_reference(cs, flbl, line, 0)) return 0;
        *out_op = 1;
        *out_ival = (int32_t)flbl;
        return 1;
    }
    if (cur(cs)->kind == TOK_STRING) {
        const char *fstr = fn_pool_str(cs, cur(cs)->str_off);
        int16_t fidx = -1;
        advance(cs);
        if (!compile_format_spec(cs, fstr, 0, line, &fidx)) return 0;
        *out_op = 2;
        *out_b = fidx;
        return 1;
    }
    if (cur(cs)->kind == TOK_IDENT) {
        const char *cname = fn_pool_str(cs, cur(cs)->str_off);
        int16_t sidx = sym_find(cs, cname);
        if (sidx >= 0 && cs->syms[sidx].sclass == SC_PARAM_CONST && cs->syms[sidx].type == TY_CHAR) {
            const char *fstr = fn_pool_str(cs, cs->syms[sidx].const_str_off);
            int16_t fidx = -1;
            advance(cs);
            if (!compile_format_spec(cs, fstr, 0, line, &fidx)) return 0;
            *out_op = 2;
            *out_b = fidx;
            return 1;
        }
    }
    fn_error(cs, DIAG_SYNTAX, line, "Expected '*', FORMAT label, or format string");
    return 0;
}

/* ANSI X3.9-1978 Section 12.8.1 READ / WRITE control information list */
static int parse_rw_cilist(CompilerState *cs, int is_read, uint16_t line,
                           int16_t *out_f_op, int16_t *out_f_b, int32_t *out_f_ival,
                           int16_t *out_io_spec) {
    int pos = 0;
    int seen_kw = 0;
    int has_unit = 0, has_fmt = 0, has_iostat = 0, has_err = 0, has_end = 0;
    int unit_is_console = 0;
    int16_t unit_expr = -1, iostat_expr = -1;
    uint32_t err_label = 0, end_label = 0;

    *out_f_op = 0;
    *out_f_b = -1;
    *out_f_ival = 0;
    *out_io_spec = -1;

    if (cur(cs)->kind == TOK_RPAREN) {
        fn_error(cs, DIAG_SEMA, line, "%s statement requires a UNIT specifier",
                 is_read ? "READ" : "WRITE");
        return 0;
    }

    do {
        if ((cur(cs)->kind == TOK_IDENT || cur(cs)->kind == KW_END) &&
            peek(cs, 1)->kind == TOK_ASSIGN) {
            char kbuf[16];
            size_t ki = 0;
            const char *raw_k = (cur(cs)->kind == KW_END) ? "END" : (&cs->str_pool[cur(cs)->str_off]);
            while (raw_k[ki] && ki + 1 < sizeof(kbuf)) {
                char ch = raw_k[ki];
                if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 'a' + 'A');
                kbuf[ki++] = ch;
            }
            kbuf[ki] = '\0';
            seen_kw = 1;
            advance(cs); /* specifier keyword */
            advance(cs); /* '='               */

            if (strcmp(kbuf, "UNIT") == 0) {
                if (has_unit) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate UNIT= specifier");
                    return 0;
                }
                if (match(cs, TOK_STAR)) {
                    unit_is_console = 1;
                } else {
                    unit_expr = parse_logical_expr(cs);
                    if (unit_expr < 0) return 0;
                }
                has_unit = 1;
            } else if (strcmp(kbuf, "FMT") == 0) {
                if (has_fmt) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate FMT= specifier");
                    return 0;
                }
                if (!parse_io_fmt_spec(cs, out_f_op, out_f_b, out_f_ival, line)) return 0;
                has_fmt = 1;
            } else if (strcmp(kbuf, "IOSTAT") == 0) {
                if (has_iostat) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate IOSTAT= specifier");
                    return 0;
                }
                iostat_expr = parse_lvalue(cs);
                if (iostat_expr < 0) return 0;
                has_iostat = 1;
            } else if (strcmp(kbuf, "ERR") == 0) {
                if (has_err) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate ERR= specifier");
                    return 0;
                }
                if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999L) {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected statement label (1..99999) after ERR=");
                    return 0;
                }
                err_label = (uint32_t)cur(cs)->ival;
                advance(cs);
                if (!lbl_reference(cs, err_label, line, 1)) return 0;
                has_err = 1;
            } else if (strcmp(kbuf, "END") == 0) {
                if (!is_read) {
                    fn_error(cs, DIAG_SEMA, line, "END= specifier is only allowed in READ statements");
                    return 0;
                }
                if (has_end) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate END= specifier");
                    return 0;
                }
                if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999L) {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected statement label (1..99999) after END=");
                    return 0;
                }
                end_label = (uint32_t)cur(cs)->ival;
                advance(cs);
                if (!lbl_reference(cs, end_label, line, 1)) return 0;
                has_end = 1;
            } else if (strcmp(kbuf, "REC") == 0) {
                fn_error(cs, DIAG_UNSUPPORTED, line,
                         "Direct-access REC= specifier is not supported on sequential SD-DOS files");
                return 0;
            } else {
                fn_error(cs, DIAG_SYNTAX, line, "Invalid %s specifier '%s='",
                         is_read ? "READ" : "WRITE", kbuf);
                return 0;
            }
        } else if (!seen_kw && pos == 0) {
            if (match(cs, TOK_STAR)) {
                unit_is_console = 1;
            } else {
                unit_expr = parse_logical_expr(cs);
                if (unit_expr < 0) return 0;
            }
            has_unit = 1;
        } else if (!seen_kw && pos == 1) {
            if (!parse_io_fmt_spec(cs, out_f_op, out_f_b, out_f_ival, line)) return 0;
            has_fmt = 1;
        } else {
            fn_error(cs, DIAG_SYNTAX, line, "Expected 'KEY=value' specifier in %s control list",
                     is_read ? "READ" : "WRITE");
            return 0;
        }
        pos++;
    } while (match(cs, TOK_COMMA));

    if (!has_unit) {
        fn_error(cs, DIAG_SEMA, line, "%s statement requires a UNIT specifier",
                 is_read ? "READ" : "WRITE");
        return 0;
    }
    if (!has_fmt) {
        fn_error(cs, DIAG_UNSUPPORTED, line,
                 "Unformatted %s (missing FMT specifier) is not supported in Phase 5",
                 is_read ? "READ" : "WRITE");
        return 0;
    }

    if (!has_iostat && !has_err && !has_end) {
        if (unit_is_console) return 1;
        if (unit_expr >= 0 && cs->nodes[unit_expr].kind == ND_INT &&
            cs->nodes[unit_expr].ival == (is_read ? 5L : 6L)) {
            return 1;
        }
    }

    if (cs->io_spec_count >= FN_MAX_IO_SPECS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many I/O control lists in unit (max %u)",
                 FN_MAX_IO_SPECS);
        return 0;
    }
    {
        int16_t idx = (int16_t)cs->io_spec_count++;
        cs->io_specs[idx].unit_expr   = unit_is_console ? -1 : unit_expr;
        cs->io_specs[idx].file_expr   = -1;
        cs->io_specs[idx].status_expr = -1;
        cs->io_specs[idx].access_expr = -1;
        cs->io_specs[idx].form_expr   = -1;
        cs->io_specs[idx].blank_expr  = -1;
        cs->io_specs[idx].iostat_expr = iostat_expr;
        cs->io_specs[idx].exist_expr  = -1;
        cs->io_specs[idx].opened_expr = -1;
        cs->io_specs[idx].named_expr  = -1;
        cs->io_specs[idx].number_expr = -1;
        cs->io_specs[idx].name_expr   = -1;
        cs->io_specs[idx].fmt_b       = *out_f_b;
        cs->io_specs[idx].fmt_ival    = *out_f_ival;
        cs->io_specs[idx].err_label   = err_label;
        cs->io_specs[idx].end_label   = end_label;
        cs->io_specs[idx].fmt_op      = (uint8_t)(*out_f_op);
        cs->io_specs[idx].io_kind     = (uint8_t)(is_read ? IO_KIND_READ : IO_KIND_WRITE);
        *out_io_spec = idx;
    }
    return 1;
}

/* ANSI X3.9-1978 Section 12.10 OPEN / CLOSE control information list */
static int parse_open_close_stmt(CompilerState *cs, int is_close, uint16_t line, int16_t *out_root) {
    int16_t idx, nd;
    int first = 1;
    int has_unit = 0, has_file = 0, has_status = 0, has_access = 0;
    int has_form = 0, has_blank = 0, has_iostat = 0, has_err = 0;

    if (cs->io_spec_count >= FN_MAX_IO_SPECS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many OPEN/CLOSE statements in unit (max %u)",
                 FN_MAX_IO_SPECS);
        return 0;
    }
    idx = (int16_t)cs->io_spec_count++;
    cs->io_specs[idx].unit_expr   = -1;
    cs->io_specs[idx].file_expr   = -1;
    cs->io_specs[idx].status_expr = -1;
    cs->io_specs[idx].access_expr = -1;
    cs->io_specs[idx].form_expr   = -1;
    cs->io_specs[idx].blank_expr  = -1;
    cs->io_specs[idx].iostat_expr = -1;
    cs->io_specs[idx].exist_expr  = -1;
    cs->io_specs[idx].opened_expr = -1;
    cs->io_specs[idx].named_expr  = -1;
    cs->io_specs[idx].number_expr = -1;
    cs->io_specs[idx].name_expr   = -1;
    cs->io_specs[idx].fmt_b       = -1;
    cs->io_specs[idx].fmt_ival    = 0;
    cs->io_specs[idx].err_label   = 0;
    cs->io_specs[idx].end_label   = 0;
    cs->io_specs[idx].fmt_op      = 0;
    cs->io_specs[idx].io_kind     = (uint8_t)(is_close ? IO_KIND_CLOSE : IO_KIND_OPEN);

    if (!expect(cs, TOK_LPAREN, is_close ? "'(' after CLOSE" : "'(' after OPEN")) return 0;

    do {
        if ((cur(cs)->kind == TOK_IDENT || cur(cs)->kind == KW_END) && peek(cs, 1)->kind == TOK_ASSIGN) {
            char kbuf[16];
            size_t ki = 0;
            const char *raw_k = (cur(cs)->kind == KW_END) ? "END" : (&cs->str_pool[cur(cs)->str_off]);
            while (raw_k[ki] && ki + 1 < sizeof(kbuf)) {
                char ch = raw_k[ki];
                if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 'a' + 'A');
                kbuf[ki++] = ch;
            }
            kbuf[ki] = '\0';
            advance(cs); /* specifier keyword */
            advance(cs); /* '='               */

            if (strcmp(kbuf, "UNIT") == 0) {
                if (has_unit) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate UNIT= specifier");
                    return 0;
                }
                if (cur(cs)->kind == TOK_STAR) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Console unit '*' is not allowed in %s statement",
                             is_close ? "CLOSE" : "OPEN");
                    return 0;
                }
                cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].unit_expr < 0) return 0;
                has_unit = 1;
            } else if (!is_close && strcmp(kbuf, "FILE") == 0) {
                if (has_file) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate FILE= specifier");
                    return 0;
                }
                cs->io_specs[idx].file_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].file_expr < 0) return 0;
                has_file = 1;
            } else if (strcmp(kbuf, "STATUS") == 0) {
                if (has_status) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate STATUS= specifier");
                    return 0;
                }
                cs->io_specs[idx].status_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].status_expr < 0) return 0;
                has_status = 1;
            } else if (!is_close && strcmp(kbuf, "ACCESS") == 0) {
                if (has_access) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate ACCESS= specifier");
                    return 0;
                }
                cs->io_specs[idx].access_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].access_expr < 0) return 0;
                has_access = 1;
            } else if (!is_close && strcmp(kbuf, "FORM") == 0) {
                if (has_form) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate FORM= specifier");
                    return 0;
                }
                cs->io_specs[idx].form_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].form_expr < 0) return 0;
                has_form = 1;
            } else if (!is_close && strcmp(kbuf, "BLANK") == 0) {
                if (has_blank) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate BLANK= specifier");
                    return 0;
                }
                cs->io_specs[idx].blank_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].blank_expr < 0) return 0;
                has_blank = 1;
            } else if (strcmp(kbuf, "IOSTAT") == 0) {
                if (has_iostat) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate IOSTAT= specifier");
                    return 0;
                }
                cs->io_specs[idx].iostat_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].iostat_expr < 0) return 0;
                has_iostat = 1;
            } else if (strcmp(kbuf, "ERR") == 0) {
                if (has_err) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate ERR= specifier");
                    return 0;
                }
                if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999L) {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected statement label (1..99999) after ERR=");
                    return 0;
                }
                cs->io_specs[idx].err_label = (uint32_t)cur(cs)->ival;
                advance(cs);
                if (!lbl_reference(cs, cs->io_specs[idx].err_label, line, 1)) return 0;
                has_err = 1;
            } else if (!is_close && strcmp(kbuf, "RECL") == 0) {
                fn_error(cs, DIAG_UNSUPPORTED, line,
                         "Direct-access RECL= specifier is not supported on sequential SD-DOS files");
                return 0;
            } else {
                fn_error(cs, DIAG_SYNTAX, line, "Invalid %s specifier '%s='",
                         is_close ? "CLOSE" : "OPEN", kbuf);
                return 0;
            }
        } else if (first) {
            if (cur(cs)->kind == TOK_STAR) {
                fn_error(cs, DIAG_SEMA, line,
                         "Console unit '*' is not allowed in %s statement",
                         is_close ? "CLOSE" : "OPEN");
                return 0;
            }
            cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
            if (cs->io_specs[idx].unit_expr < 0) return 0;
            has_unit = 1;
        } else {
            fn_error(cs, DIAG_SYNTAX, line,
                     "Expected 'KEY=value' specifier in %s control list",
                     is_close ? "CLOSE" : "OPEN");
            return 0;
        }
        first = 0;
    } while (match(cs, TOK_COMMA));

    if (!expect(cs, TOK_RPAREN, is_close ? "')' after CLOSE" : "')' after OPEN")) return 0;
    if (!has_unit) {
        fn_error(cs, DIAG_SEMA, line, "%s statement requires a UNIT specifier",
                 is_close ? "CLOSE" : "OPEN");
        return 0;
    }

    nd = ast_new(cs, is_close ? ND_CLOSE : ND_OPEN, TY_VOID, line);
    if (nd < 0) return 0;
    cs->nodes[nd].a = idx;
    *out_root = nd;
    return expect_eol(cs);
}


static void io_spec_init_empty(IoSpec *sp, uint8_t io_kind) {
    sp->unit_expr   = -1;
    sp->file_expr   = -1;
    sp->status_expr = -1;
    sp->access_expr = -1;
    sp->form_expr   = -1;
    sp->blank_expr  = -1;
    sp->iostat_expr = -1;
    sp->exist_expr  = -1;
    sp->opened_expr = -1;
    sp->named_expr  = -1;
    sp->number_expr = -1;
    sp->name_expr   = -1;
    sp->fmt_b       = -1;
    sp->fmt_ival    = 0;
    sp->err_label   = 0;
    sp->end_label   = 0;
    sp->fmt_op      = 0;
    sp->io_kind     = io_kind;
}

static void tok_upper_ident(const CompilerState *cs, const Token *t, char *kbuf, size_t ksz) {
    size_t ki = 0;
    const char *raw_k = (t->kind == KW_END) ? "END" : (&cs->str_pool[t->str_off]);
    while (raw_k[ki] && ki + 1 < ksz) {
        char ch = raw_k[ki];
        if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 'a' + 'A');
        kbuf[ki++] = ch;
    }
    kbuf[ki] = '\0';
}

/* Return 1 if cur(cs) is '(' and its matching ')' is immediately followed by TOK_EOL */
static int lparen_closes_at_eol(const CompilerState *cs) {
    uint16_t p = cs->tok_pos;
    int depth = 0;
    if (p >= cs->tok_count || cs->toks[p].kind != TOK_LPAREN) return 0;
    while (p < cs->tok_count && cs->toks[p].kind != TOK_EOL && cs->toks[p].kind != TOK_EOF) {
        if (cs->toks[p].kind == TOK_LPAREN) depth++;
        else if (cs->toks[p].kind == TOK_RPAREN) {
            depth--;
            if (depth == 0) {
                return (p + 1 < cs->tok_count && cs->toks[p + 1].kind == TOK_EOL) ? 1 : 0;
            }
        }
        p++;
    }
    return 1; /* Let control-list parser emit the syntax error for unclosed '(' */
}

/* ANSI X3.9-1978 Section 12.10.4: REWIND, BACKSPACE, ENDFILE (u or ([UNIT=]u, IOSTAT=, ERR=)) */
static int parse_pos_stmt(CompilerState *cs, uint8_t io_kind, NodeKind nk,
                          const char *sname, uint16_t line, int16_t *out_root) {
    int16_t idx, nd;
    if (cs->io_spec_count >= FN_MAX_IO_SPECS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many I/O control lists in unit (max %u)", FN_MAX_IO_SPECS);
        return 0;
    }
    idx = (int16_t)cs->io_spec_count++;
    io_spec_init_empty(&cs->io_specs[idx], io_kind);

    if (lparen_closes_at_eol(cs)) {
        int first = 1, has_unit = 0, has_iostat = 0, has_err = 0;
        advance(cs); /* '(' */
        do {
            if ((cur(cs)->kind == TOK_IDENT || cur(cs)->kind == KW_END) &&
                peek(cs, 1)->kind == TOK_ASSIGN) {
                char kbuf[16];
                tok_upper_ident(cs, cur(cs), kbuf, sizeof(kbuf));
                advance(cs);
                advance(cs);
                if (strcmp(kbuf, "UNIT") == 0) {
                    if (has_unit) {
                        fn_error(cs, DIAG_SYNTAX, line, "Duplicate UNIT= specifier in %s", sname);
                        return 0;
                    }
                    if (cur(cs)->kind == TOK_STAR) {
                        fn_error(cs, DIAG_SEMA, line, "Console unit '*' is not allowed in %s", sname);
                        return 0;
                    }
                    cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
                    if (cs->io_specs[idx].unit_expr < 0) return 0;
                    has_unit = 1;
                } else if (strcmp(kbuf, "IOSTAT") == 0) {
                    if (has_iostat) {
                        fn_error(cs, DIAG_SYNTAX, line, "Duplicate IOSTAT= specifier in %s", sname);
                        return 0;
                    }
                    cs->io_specs[idx].iostat_expr = parse_lvalue(cs);
                    if (cs->io_specs[idx].iostat_expr < 0) return 0;
                    has_iostat = 1;
                } else if (strcmp(kbuf, "ERR") == 0) {
                    if (has_err) {
                        fn_error(cs, DIAG_SYNTAX, line, "Duplicate ERR= specifier in %s", sname);
                        return 0;
                    }
                    if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999L) {
                        fn_error(cs, DIAG_SYNTAX, line, "Expected statement label (1..99999) after ERR=");
                        return 0;
                    }
                    cs->io_specs[idx].err_label = (uint32_t)cur(cs)->ival;
                    advance(cs);
                    if (!lbl_reference(cs, cs->io_specs[idx].err_label, line, 1)) return 0;
                    has_err = 1;
                } else {
                    fn_error(cs, DIAG_SYNTAX, line, "Invalid %s specifier '%s='", sname, kbuf);
                    return 0;
                }
            } else if (first) {
                if (cur(cs)->kind == TOK_STAR) {
                    fn_error(cs, DIAG_SEMA, line, "Console unit '*' is not allowed in %s", sname);
                    return 0;
                }
                cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].unit_expr < 0) return 0;
                has_unit = 1;
            } else {
                fn_error(cs, DIAG_SYNTAX, line, "Expected 'KEY=value' specifier in %s control list", sname);
                return 0;
            }
            first = 0;
        } while (match(cs, TOK_COMMA));

        if (!expect(cs, TOK_RPAREN, "')' after control list")) return 0;
        if (!has_unit) {
            fn_error(cs, DIAG_SEMA, line, "%s statement requires a UNIT specifier", sname);
            return 0;
        }
    } else {
        if (cur(cs)->kind == TOK_STAR) {
            fn_error(cs, DIAG_SEMA, line, "Console unit '*' is not allowed in %s", sname);
            return 0;
        }
        cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
        if (cs->io_specs[idx].unit_expr < 0) return 0;
    }

    nd = ast_new(cs, nk, TY_VOID, line);
    if (nd < 0) return 0;
    cs->nodes[nd].a = idx;
    *out_root = nd;
    return expect_eol(cs);
}

/* ANSI X3.9-1978 Section 12.10.3: INQUIRE (iflist / iulist) */
static int parse_inquire_stmt(CompilerState *cs, uint16_t line, int16_t *out_root) {
    int16_t idx, nd;
    int first = 1;
    int has_unit = 0, has_file = 0, has_iostat = 0, has_err = 0;
    int has_exist = 0, has_opened = 0, has_named = 0, has_number = 0, has_name = 0;
    int has_access = 0, has_form = 0, has_blank = 0;

    if (cs->io_spec_count >= FN_MAX_IO_SPECS) {
        fn_error(cs, DIAG_LIMIT, line, "Too many I/O control lists in unit (max %u)", FN_MAX_IO_SPECS);
        return 0;
    }
    idx = (int16_t)cs->io_spec_count++;
    io_spec_init_empty(&cs->io_specs[idx], IO_KIND_INQUIRE);

    if (!expect(cs, TOK_LPAREN, "'(' after INQUIRE")) return 0;

    do {
        if ((cur(cs)->kind == TOK_IDENT || cur(cs)->kind == KW_END) &&
            peek(cs, 1)->kind == TOK_ASSIGN) {
            char kbuf[16];
            tok_upper_ident(cs, cur(cs), kbuf, sizeof(kbuf));
            advance(cs);
            advance(cs);

            if (strcmp(kbuf, "UNIT") == 0) {
                if (has_unit) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate UNIT= specifier in INQUIRE");
                    return 0;
                }
                if (cur(cs)->kind == TOK_STAR) {
                    fn_error(cs, DIAG_SEMA, line, "Console unit '*' is not allowed in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].unit_expr < 0) return 0;
                has_unit = 1;
            } else if (strcmp(kbuf, "FILE") == 0) {
                if (has_file) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate FILE= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].file_expr = parse_logical_expr(cs);
                if (cs->io_specs[idx].file_expr < 0) return 0;
                has_file = 1;
            } else if (strcmp(kbuf, "IOSTAT") == 0) {
                if (has_iostat) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate IOSTAT= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].iostat_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].iostat_expr < 0) return 0;
                has_iostat = 1;
            } else if (strcmp(kbuf, "ERR") == 0) {
                if (has_err) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate ERR= specifier in INQUIRE");
                    return 0;
                }
                if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999L) {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected statement label (1..99999) after ERR=");
                    return 0;
                }
                cs->io_specs[idx].err_label = (uint32_t)cur(cs)->ival;
                advance(cs);
                if (!lbl_reference(cs, cs->io_specs[idx].err_label, line, 1)) return 0;
                has_err = 1;
            } else if (strcmp(kbuf, "EXIST") == 0) {
                if (has_exist) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate EXIST= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].exist_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].exist_expr < 0) return 0;
                has_exist = 1;
            } else if (strcmp(kbuf, "OPENED") == 0) {
                if (has_opened) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate OPENED= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].opened_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].opened_expr < 0) return 0;
                has_opened = 1;
            } else if (strcmp(kbuf, "NAMED") == 0) {
                if (has_named) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate NAMED= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].named_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].named_expr < 0) return 0;
                has_named = 1;
            } else if (strcmp(kbuf, "NUMBER") == 0) {
                if (has_number) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate NUMBER= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].number_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].number_expr < 0) return 0;
                has_number = 1;
            } else if (strcmp(kbuf, "NAME") == 0) {
                if (has_name) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate NAME= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].name_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].name_expr < 0) return 0;
                has_name = 1;
            } else if (strcmp(kbuf, "ACCESS") == 0) {
                if (has_access) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate ACCESS= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].access_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].access_expr < 0) return 0;
                has_access = 1;
            } else if (strcmp(kbuf, "FORM") == 0) {
                if (has_form) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate FORM= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].form_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].form_expr < 0) return 0;
                has_form = 1;
            } else if (strcmp(kbuf, "BLANK") == 0) {
                if (has_blank) {
                    fn_error(cs, DIAG_SYNTAX, line, "Duplicate BLANK= specifier in INQUIRE");
                    return 0;
                }
                cs->io_specs[idx].blank_expr = parse_lvalue(cs);
                if (cs->io_specs[idx].blank_expr < 0) return 0;
                has_blank = 1;
            } else if (strcmp(kbuf, "DIRECT") == 0 || strcmp(kbuf, "SEQUENTIAL") == 0 ||
                       strcmp(kbuf, "FORMATTED") == 0 || strcmp(kbuf, "UNFORMATTED") == 0 ||
                       strcmp(kbuf, "RECL") == 0 || strcmp(kbuf, "NEXTREC") == 0) {
                fn_error(cs, DIAG_UNSUPPORTED, line,
                         "INQUIRE specifier '%s=' is outside the supported subset", kbuf);
                return 0;
            } else {
                fn_error(cs, DIAG_SYNTAX, line, "Invalid INQUIRE specifier '%s='", kbuf);
                return 0;
            }
        } else if (first) {
            if (cur(cs)->kind == TOK_STAR) {
                fn_error(cs, DIAG_SEMA, line, "Console unit '*' is not allowed in INQUIRE");
                return 0;
            }
            cs->io_specs[idx].unit_expr = parse_logical_expr(cs);
            if (cs->io_specs[idx].unit_expr < 0) return 0;
            has_unit = 1;
        } else {
            fn_error(cs, DIAG_SYNTAX, line, "Expected 'KEY=value' specifier in INQUIRE list");
            return 0;
        }
        first = 0;
    } while (match(cs, TOK_COMMA));

    if (!expect(cs, TOK_RPAREN, "')' after INQUIRE")) return 0;
    if (has_unit && has_file) {
        fn_error(cs, DIAG_SEMA, line,
                 "INQUIRE cannot specify both UNIT= and FILE= (F77 12.10.3)");
        return 0;
    }
    if (!has_unit && !has_file) {
        fn_error(cs, DIAG_SEMA, line,
                 "INQUIRE requires either a UNIT= or FILE= specifier (F77 12.10.3)");
        return 0;
    }

    nd = ast_new(cs, ND_INQUIRE, TY_VOID, line);
    if (nd < 0) return 0;
    cs->nodes[nd].a = idx;
    *out_root = nd;
    return expect_eol(cs);
}

static int parse_exec_stmt(CompilerState *cs, int16_t *out_root) {
    *out_root = -1;
    uint16_t line = cur(cs)->line;

    /* Assignment: IDENT = expr  or  IDENT(...) = expr */
    if (cur(cs)->kind == TOK_IDENT &&
        (peek(cs, 1)->kind == TOK_ASSIGN || peek(cs, 1)->kind == TOK_LPAREN)) {
        int16_t lhs = parse_lvalue(cs);
        int16_t rhs, nd;
        if (lhs < 0) return 0;
        if (!expect(cs, TOK_ASSIGN, "'=' in assignment")) return 0;
        rhs = parse_logical_expr(cs);
        if (rhs < 0) return 0;
        if (cs->nodes[lhs].type != cs->nodes[rhs].type &&
            !(is_num_type(cs->nodes[lhs].type) && is_num_type(cs->nodes[rhs].type))) {
            fn_error(cs, DIAG_SEMA, line, "Type mismatch in assignment (%s vs %s)",
                     fn_type_name(cs->nodes[lhs].type), fn_type_name(cs->nodes[rhs].type));
            return 0;
        }
        nd = ast_new(cs, ND_ASSIGN, cs->nodes[lhs].type, line);
        if (nd < 0) return 0;
        cs->nodes[nd].a = lhs;
        cs->nodes[nd].b = rhs;
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_GOTO)) {
        uint32_t target;
        int16_t nd;
        if (cur(cs)->kind == TOK_LPAREN || cur(cs)->kind == TOK_IDENT) {
            fn_error(cs, DIAG_UNSUPPORTED, line, "Computed/assigned GOTO deferred to Phase 4");
            return 0;
        }
        if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999) {
            fn_error(cs, DIAG_SYNTAX, line, "Expected statement label (1..99999) after GOTO");
            return 0;
        }
        target = (uint32_t)cur(cs)->ival;
        advance(cs);
        if (!lbl_reference(cs, target, line, 1)) return 0;
        nd = ast_new(cs, ND_GOTO, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].ival = (int32_t)target;
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_IF)) {
        int16_t cond, nd;
        if (!expect(cs, TOK_LPAREN, "'(' after IF")) return 0;
        cond = parse_logical_expr(cs);
        if (cond < 0) return 0;
        if (!expect(cs, TOK_RPAREN, "')' after IF condition")) return 0;

        if (cur(cs)->kind == TOK_INT) {
            fn_error(cs, DIAG_UNSUPPORTED, line, "Arithmetic IF (L1,L2,L3) not supported in v1");
            return 0;
        }
        if (cs->nodes[cond].type != TY_LOGICAL16) {
            fn_error(cs, DIAG_SEMA, line, "IF condition must evaluate to LOGICAL");
            return 0;
        }

        if (match(cs, KW_THEN)) {
            if (cs->ctrl_depth >= FN_MAX_CTRL_DEPTH) {
                fn_error(cs, DIAG_LIMIT, line, "Control nesting exceeds %u", FN_MAX_CTRL_DEPTH);
                return 0;
            }
            cs->ctrl_stack[cs->ctrl_depth].kind = CTRL_IF;
            cs->ctrl_stack[cs->ctrl_depth].open_line = line;
            cs->ctrl_stack[cs->ctrl_depth].seen_else = 0;
            cs->ctrl_depth++;
            nd = ast_new(cs, ND_IF_BLOCK, TY_VOID, line);
            if (nd < 0) return 0;
            cs->nodes[nd].a = cond;
            *out_root = nd;
            return expect_eol(cs);
        }

        /* Single-statement Logical IF (...) stmt */
        if (cur(cs)->kind == KW_DO || cur(cs)->kind == KW_IF ||
            cur(cs)->kind == KW_ELSE || cur(cs)->kind == KW_ELSEIF ||
            cur(cs)->kind == KW_ENDIF || cur(cs)->kind == KW_END ||
            cur(cs)->kind == KW_FORMAT) {
            fn_error(cs, DIAG_SYNTAX, line, "Illegal target statement inside logical IF");
            return 0;
        }
        nd = ast_new(cs, ND_IF_LOGICAL, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].a = cond;
        {
            int16_t body_root = -1;
            if (!parse_exec_stmt(cs, &body_root)) return 0;
            cs->nodes[nd].b = body_root;
        }
        *out_root = nd;
        return 1;
    }

    if (match(cs, KW_ELSEIF)) {
        int16_t cond, nd;
        if (cs->ctrl_depth == 0 || cs->ctrl_stack[cs->ctrl_depth - 1].kind != CTRL_IF) {
            fn_error(cs, DIAG_SYNTAX, line, "ELSEIF without matching IF ... THEN");
            return 0;
        }
        if (cs->ctrl_stack[cs->ctrl_depth - 1].seen_else) {
            fn_error(cs, DIAG_SYNTAX, line, "ELSEIF cannot appear after ELSE");
            return 0;
        }
        if (!expect(cs, TOK_LPAREN, "'(' after ELSEIF")) return 0;
        cond = parse_logical_expr(cs);
        if (cond < 0) return 0;
        if (!expect(cs, TOK_RPAREN, "')' after ELSEIF condition")) return 0;
        if (!expect(cs, KW_THEN, "THEN after ELSEIF (...)")) return 0;
        if (cs->nodes[cond].type != TY_LOGICAL16) {
            fn_error(cs, DIAG_SEMA, line, "ELSEIF condition must be LOGICAL");
            return 0;
        }
        nd = ast_new(cs, ND_ELSEIF, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].a = cond;
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_ELSE)) {
        if (cs->ctrl_depth == 0 || cs->ctrl_stack[cs->ctrl_depth - 1].kind != CTRL_IF) {
            fn_error(cs, DIAG_SYNTAX, line, "ELSE without matching IF ... THEN");
            return 0;
        }
        if (cs->ctrl_stack[cs->ctrl_depth - 1].seen_else) {
            fn_error(cs, DIAG_SYNTAX, line, "Duplicate ELSE in IF block");
            return 0;
        }
        cs->ctrl_stack[cs->ctrl_depth - 1].seen_else = 1;
        *out_root = ast_new(cs, ND_ELSE, TY_VOID, line);
        if (*out_root < 0) return 0;
        return expect_eol(cs);
    }

    if (match(cs, KW_ENDIF)) {
        if (cs->ctrl_depth == 0 || cs->ctrl_stack[cs->ctrl_depth - 1].kind != CTRL_IF) {
            fn_error(cs, DIAG_SYNTAX, line, "ENDIF without matching IF ... THEN");
            return 0;
        }
        cs->ctrl_depth--;
        *out_root = ast_new(cs, ND_ENDIF, TY_VOID, line);
        if (*out_root < 0) return 0;
        return expect_eol(cs);
    }

    if (match(cs, KW_DO)) {
        uint32_t target;
        const char *vname;
        int16_t vsym, e1, e2, e3 = -1, nd;

        if (cur(cs)->kind != TOK_INT || cur(cs)->ival <= 0 || cur(cs)->ival > 99999) {
            fn_error(cs, DIAG_SYNTAX, line, "Expected terminal label after DO (e.g. DO 10 I = 1, N)");
            return 0;
        }
        target = (uint32_t)cur(cs)->ival;
        advance(cs);
        match(cs, TOK_COMMA); /* Optional F77 comma: DO 10, I = 1, N */

        if (cur(cs)->kind != TOK_IDENT) {
            fn_error(cs, DIAG_SYNTAX, line, "Expected DO control variable");
            return 0;
        }
        vname = fn_pool_str(cs, cur(cs)->str_off);
        advance(cs);

        vsym = sym_resolve_var(cs, vname, line);
        if (vsym < 0) return 0;
        if (cs->syms[vsym].type != TY_INT16 || cs->syms[vsym].ndim > 0 ||
            cs->syms[vsym].sclass == SC_PARAM_CONST) {
            fn_error(cs, DIAG_SEMA, line, "DO control variable '%s' must be scalar INTEGER", vname);
            return 0;
        }
        if (is_active_do_var(cs, vsym)) {
            fn_error(cs, DIAG_SEMA, line, "Nested DO loop reuses active DO variable '%s'", vname);
            return 0;
        }

        if (!expect(cs, TOK_ASSIGN, "'=' in DO statement")) return 0;
        e1 = parse_expr(cs);
        if (e1 < 0) return 0;
        if (!expect(cs, TOK_COMMA, "',' after DO initial expression")) return 0;
        e2 = parse_expr(cs);
        if (e2 < 0) return 0;
        if (match(cs, TOK_COMMA)) {
            e3 = parse_expr(cs);
            if (e3 < 0) return 0;
            if (cs->nodes[e3].kind == ND_INT && cs->nodes[e3].ival == 0) {
                fn_error(cs, DIAG_SEMA, line, "DO loop step increment cannot be 0");
                return 0;
            }
        }
        if (cs->nodes[e1].type != TY_INT16 || cs->nodes[e2].type != TY_INT16 ||
            (e3 >= 0 && cs->nodes[e3].type != TY_INT16)) {
            fn_error(cs, DIAG_SEMA, line, "DO loop bounds and step must be INTEGER");
            return 0;
        }

        if (!lbl_reference(cs, target, line, 1)) return 0;
        {
            int16_t lidx = lbl_get_or_add(cs, target);
            if (lidx >= 0 && cs->labels[lidx].defined) {
                fn_error(cs, DIAG_SEMA, line,
                         "DO terminal label %s must follow DO statement", fn_fmt_i32((int32_t)target));
                return 0;
            }
        }

        if (cs->ctrl_depth >= FN_MAX_CTRL_DEPTH) {
            fn_error(cs, DIAG_LIMIT, line, "Control nesting exceeds %u", FN_MAX_CTRL_DEPTH);
            return 0;
        }
        cs->ctrl_stack[cs->ctrl_depth].kind = CTRL_DO;
        cs->ctrl_stack[cs->ctrl_depth].target_label = target;
        cs->ctrl_stack[cs->ctrl_depth].var_sym = vsym;
        cs->ctrl_stack[cs->ctrl_depth].open_line = line;
        cs->ctrl_depth++;

        nd = ast_new(cs, ND_DO, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].op = vsym;
        cs->nodes[nd].a = e1;
        cs->nodes[nd].b = e2;
        cs->nodes[nd].c = e3;
        cs->nodes[nd].ival = (int32_t)target;
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_ENDDO)) {
        fn_error(cs, DIAG_UNSUPPORTED, line, "ENDDO is Fortran 90; use labeled DO 10 ... 10 CONTINUE");
        return 0;
    }

    if (match(cs, KW_CALL)) {
        const char *sname;
        int16_t sidx, gidx, first_arg = -1, prev_arg = -1, nd;
        GlobalSym *g;
        uint8_t argc = 0;

        if (cur(cs)->kind != TOK_IDENT) {
            fn_error(cs, DIAG_SYNTAX, line, "Expected subroutine name after CALL");
            return 0;
        }
        sname = fn_pool_str(cs, cur(cs)->str_off);
        advance(cs);

        if (strcmp(sname, cs->unit_name) == 0) {
            fn_error(cs, DIAG_SEMA, line, "Recursive CALL to '%s' is illegal in FORTRAN 77", sname);
            return 0;
        }

        sidx = sym_find(cs, sname);
        if (sidx >= 0 && cs->syms[sidx].sclass != SC_EXTERNAL && cs->syms[sidx].sclass != SC_UNKNOWN) {
            if (cs->syms[sidx].sclass == SC_INTRINSIC && !cs->syms[sidx].explicit_type) {
                cs->syms[sidx].sclass = SC_EXTERNAL;
            } else {
                fn_error(cs, DIAG_SEMA, line, "'%s' is a local variable/constant, not a SUBROUTINE", sname);
                return 0;
            }
        }

        if (match(cs, TOK_LPAREN)) {
            if (!match(cs, TOK_RPAREN)) {
                do {
                    int16_t arg;
                    /* Allow whole-array actual argument in CALL SUB(ARR, N) */
                    if (cur(cs)->kind == TOK_IDENT &&
                        (peek(cs, 1)->kind == TOK_COMMA || peek(cs, 1)->kind == TOK_RPAREN)) {
                        const char *aname = fn_pool_str(cs, cur(cs)->str_off);
                        int16_t asidx = sym_find(cs, aname);
                        if (asidx >= 0 && cs->syms[asidx].ndim > 0) {
                            advance(cs);
                            cs->syms[asidx].used = 1;
                            arg = ast_new(cs, ND_VAR, cs->syms[asidx].type, line);
                            if (arg < 0) return 0;
                            cs->nodes[arg].a = asidx;
                        } else {
                            arg = parse_logical_expr(cs);
                        }
                    } else {
                        arg = parse_logical_expr(cs);
                    }
                    if (arg < 0) return 0;
                    if (first_arg < 0) first_arg = arg;
                    else cs->nodes[prev_arg].c = arg;
                    prev_arg = arg;
                    argc++;
                } while (match(cs, TOK_COMMA));
                if (!expect(cs, TOK_RPAREN, "')' after CALL arguments")) return 0;
            }
        }

        gidx = glob_get_or_add(cs, sname, GLOB_SUB, line);
        if (gidx < 0) return 0;
        g = &cs->globals[gidx];
        if (g->has_arity && g->arity != argc) {
            fn_error(cs, DIAG_SEMA, line, "Subroutine '%s' expects %u args, got %u",
                     sname, g->arity, argc);
            return 0;
        }
        g->arity = argc;
        g->has_arity = 1;

        nd = ast_new(cs, ND_CALL_STMT, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].a = gidx;
        cs->nodes[nd].b = first_arg;
        cs->nodes[nd].ival = argc;
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_OPEN)) {
        return parse_open_close_stmt(cs, 0, line, out_root);
    }

    if (match(cs, KW_CLOSE)) {
        return parse_open_close_stmt(cs, 1, line, out_root);
    }

    if (match(cs, KW_REWIND)) {
        return parse_pos_stmt(cs, IO_KIND_REWIND, ND_REWIND, "REWIND", line, out_root);
    }

    if (match(cs, KW_BACKSPACE)) {
        return parse_pos_stmt(cs, IO_KIND_BACKSPACE, ND_BACKSPACE, "BACKSPACE", line, out_root);
    }

    if (match(cs, KW_ENDFILE)) {
        return parse_pos_stmt(cs, IO_KIND_ENDFILE, ND_ENDFILE, "ENDFILE", line, out_root);
    }

    /* Two-word ANSI F77 'END FILE u' / 'END FILE (alist)' */
    if (cur(cs)->kind == KW_END && peek(cs, 1)->kind == TOK_IDENT) {
        char kbuf[8];
        tok_upper_ident(cs, peek(cs, 1), kbuf, sizeof(kbuf));
        if (strcmp(kbuf, "FILE") == 0) {
            advance(cs);
            advance(cs);
            return parse_pos_stmt(cs, IO_KIND_ENDFILE, ND_ENDFILE, "ENDFILE", line, out_root);
        }
    }

    if (match(cs, KW_INQUIRE)) {
        return parse_inquire_stmt(cs, line, out_root);
    }

    if (match(cs, KW_PRINT)) {
        int16_t first_item = -1, prev_item = -1, nd;
        int16_t f_op = 0, f_b = -1;
        int32_t f_ival = 0;

        if (!parse_io_fmt_spec(cs, &f_op, &f_b, &f_ival, line)) return 0;
        while (match(cs, TOK_COMMA)) {
            int16_t item = parse_logical_expr(cs);
            if (item < 0) return 0;
            if (first_item < 0) first_item = item;
            else cs->nodes[prev_item].c = item;
            prev_item = item;
        }
        nd = ast_new(cs, ND_PRINT, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].op = f_op;
        cs->nodes[nd].a = first_item;
        cs->nodes[nd].b = f_b;
        cs->nodes[nd].ival = f_ival;
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_WRITE)) {
        int16_t first_item = -1, prev_item = -1, nd;
        int16_t f_op = 0, f_b = -1, io_spec = -1;
        int32_t f_ival = 0;

        if (!expect(cs, TOK_LPAREN, "'(' after WRITE")) return 0;
        if (!parse_rw_cilist(cs, 0, line, &f_op, &f_b, &f_ival, &io_spec)) return 0;
        if (!expect(cs, TOK_RPAREN, "')' after WRITE control list")) return 0;

        if (cur(cs)->kind != TOK_EOL) {
            match(cs, TOK_COMMA);
            do {
                int16_t item = parse_logical_expr(cs);
                if (item < 0) return 0;
                if (first_item < 0) first_item = item;
                else cs->nodes[prev_item].c = item;
                prev_item = item;
            } while (match(cs, TOK_COMMA));
        }

        nd = ast_new(cs, ND_PRINT, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].a = first_item;
        if (io_spec >= 0) {
            cs->nodes[nd].op = (int16_t)(f_op | IO_OP_SPEC_BIT);
            cs->nodes[nd].b = io_spec;
            cs->nodes[nd].ival = f_ival;
        } else {
            cs->nodes[nd].op = f_op;
            cs->nodes[nd].b = f_b;
            cs->nodes[nd].ival = f_ival;
        }
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_READ)) {
        int16_t first_item = -1, prev_item = -1, nd;
        int16_t f_op = 0, f_b = -1, io_spec = -1;
        int32_t f_ival = 0;

        if (match(cs, TOK_LPAREN)) {
            if (!parse_rw_cilist(cs, 1, line, &f_op, &f_b, &f_ival, &io_spec)) return 0;
            if (!expect(cs, TOK_RPAREN, "')' after READ control list")) return 0;
            match(cs, TOK_COMMA);
        } else {
            if (!parse_io_fmt_spec(cs, &f_op, &f_b, &f_ival, line)) return 0;
            if (cur(cs)->kind != TOK_EOL) {
                if (!expect(cs, TOK_COMMA, "',' after READ format specifier")) return 0;
            }
        }

        if (cur(cs)->kind != TOK_EOL) {
            do {
                int16_t lv = parse_lvalue(cs);
                if (lv < 0) return 0;
                if (first_item < 0) first_item = lv;
                else cs->nodes[prev_item].c = lv;
                prev_item = lv;
            } while (match(cs, TOK_COMMA));
        }

        nd = ast_new(cs, ND_READ, TY_VOID, line);
        if (nd < 0) return 0;
        cs->nodes[nd].a = first_item;
        if (io_spec >= 0) {
            cs->nodes[nd].op = (int16_t)(f_op | IO_OP_SPEC_BIT);
            cs->nodes[nd].b = io_spec;
            cs->nodes[nd].ival = f_ival;
        } else {
            cs->nodes[nd].op = f_op;
            cs->nodes[nd].b = f_b;
            cs->nodes[nd].ival = f_ival;
        }
        *out_root = nd;
        return expect_eol(cs);
    }

    if (match(cs, KW_OPEN) || match(cs, KW_CLOSE)) {
        fn_error(cs, DIAG_UNSUPPORTED, line, "OPEN/CLOSE file units deferred");
        return 0;
    }

    if (match(cs, KW_RETURN)) {
        if (cs->unit_kind == GLOB_MAIN) {
            fn_error(cs, DIAG_SEMA, line, "RETURN is invalid inside main PROGRAM (use STOP or END)");
            return 0;
        }
        *out_root = ast_new(cs, ND_RETURN, TY_VOID, line);
        if (*out_root < 0) return 0;
        return expect_eol(cs);
    }

    if (match(cs, KW_STOP)) {
        if (cur(cs)->kind == TOK_INT || cur(cs)->kind == TOK_STRING) {
            advance(cs);
        }
        *out_root = ast_new(cs, ND_STOP, TY_VOID, line);
        if (*out_root < 0) return 0;
        return expect_eol(cs);
    }

    if (match(cs, KW_CONTINUE)) {
        *out_root = ast_new(cs, ND_CONTINUE, TY_VOID, line);
        if (*out_root < 0) return 0;
        return expect_eol(cs);
    }

    fn_error(cs, DIAG_SYNTAX, line, "Unrecognized executable statement");
    return 0;
}

static int is_illegal_do_terminal(NodeKind k) {
    /* ANSI F77 forbids GOTO, IF_BLOCK, ELSEIF, ELSE, ENDIF, DO, RETURN, STOP, END as DO terminal */
    return (k == ND_GOTO || k == ND_IF_BLOCK || k == ND_ELSEIF || k == ND_ELSE ||
            k == ND_ENDIF || k == ND_DO || k == ND_RETURN || k == ND_STOP);
}

static int close_matching_do_loops(CompilerState *cs, uint32_t stmt_label,
                                   NodeKind last_stmt_kind, uint16_t line) {
    int closed_any = 0;
    int i;
    if (stmt_label == 0) return 1;

    while (cs->ctrl_depth > 0 &&
           cs->ctrl_stack[cs->ctrl_depth - 1].kind == CTRL_DO &&
           cs->ctrl_stack[cs->ctrl_depth - 1].target_label == stmt_label) {
        if (is_illegal_do_terminal(last_stmt_kind)) {
            fn_error(cs, DIAG_SEMA, line,
                     "Illegal terminal statement on DO label %s (use CONTINUE)",
                     fn_fmt_i32((int32_t)stmt_label));
            return 0;
        }
        cs->ctrl_depth--;
        closed_any = 1;
    }

    for (i = 0; i < (int)cs->ctrl_depth; i++) {
        if (cs->ctrl_stack[i].kind == CTRL_DO && cs->ctrl_stack[i].target_label == stmt_label) {
            fn_error(cs, DIAG_SEMA, line,
                     "DO label %s overlaps an unclosed IF or inner DO block",
                     fn_fmt_i32((int32_t)stmt_label));
            return 0;
        }
    }
    (void)closed_any;
    return 1;
}

static int is_typed_function_header(const CompilerState *cs) {
    TokenKind k = cur(cs)->kind;
    uint16_t pos = 1;
    if (k != KW_INTEGER && k != KW_LOGICAL && k != KW_REAL &&
        k != KW_DOUBLE && k != KW_COMPLEX && k != KW_CHARACTER) {
        return 0;
    }
    if (peek(cs, pos)->kind == TOK_STAR) {
        pos++;
        if (peek(cs, pos)->kind == TOK_LPAREN) {
            int depth = 1;
            pos++;
            while (pos < cs->tok_count && depth > 0) {
                if (peek(cs, pos)->kind == TOK_LPAREN) depth++;
                else if (peek(cs, pos)->kind == TOK_RPAREN) depth--;
                pos++;
            }
        } else {
            pos++;
        }
    }
    return (peek(cs, pos)->kind == KW_FUNCTION);
}

int parse_file(CompilerState *cs, Lexer *lx) {
    int rc;
    while ((rc = lex_next_statement(cs, lx)) > 0) {
        uint16_t line = cur(cs)->line;
        uint32_t stmt_label = 0;
        uint16_t pre_node_count;
        NodeKind last_kind = ND_CONTINUE;

        if (cur(cs)->kind == TOK_LABEL_DEF) {
            stmt_label = (uint32_t)cur(cs)->ival;
            advance(cs);
        }

        if (cur(cs)->kind == KW_BLOCK) {
            const char *bdname = "_BDATA";
            char anon_bd[8];
            if (stmt_label != 0) {
                fn_error(cs, DIAG_SYNTAX, line, "BLOCK DATA header cannot carry a statement label");
                return 0;
            }
            advance(cs);
            /* Accept both `BLOCK DATA [NAME]` and lexer-joined `BLOCKDATA [NAME]` */
            match(cs, KW_DATA);
            if (cur(cs)->kind == TOK_IDENT) {
                bdname = fn_pool_str(cs, cur(cs)->str_off);
                advance(cs);
            } else {
                /* Unnamed BLOCK DATA (at most one per ANSI F77 11.4) */
                strcpy(anon_bd, "_BDATA");
                bdname = anon_bd;
            }
            if (!begin_program_unit(cs, GLOB_BLOCKDATA, bdname, TY_VOID, line)) return 0;
            if (!expect_eol(cs)) return 0;
            continue;
        }

        if (cur(cs)->kind == KW_PROGRAM) {
            const char *pname = "MAIN";
            if (stmt_label != 0) {
                fn_error(cs, DIAG_SYNTAX, line, "PROGRAM header cannot carry a statement label");
                return 0;
            }
            advance(cs);
            if (cur(cs)->kind == TOK_IDENT) {
                pname = fn_pool_str(cs, cur(cs)->str_off);
                advance(cs);
            }
            if (!begin_program_unit(cs, GLOB_MAIN, pname, TY_VOID, line)) return 0;
            if (!expect_eol(cs)) return 0;
            continue;
        }

        if (cur(cs)->kind == KW_SUBROUTINE) {
            const char *sname;
            if (stmt_label != 0) {
                fn_error(cs, DIAG_SYNTAX, line, "SUBROUTINE header cannot carry a statement label");
                return 0;
            }
            advance(cs);
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected SUBROUTINE name");
                return 0;
            }
            sname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (!begin_program_unit(cs, GLOB_SUB, sname, TY_VOID, line)) return 0;
            if (cur(cs)->kind == TOK_LPAREN) {
                if (!parse_param_list(cs, line)) return 0;
            } else {
                GlobalSym *g = &cs->globals[cs->unit_global_idx];
                if (g->has_arity && g->arity != 0) {
                    fn_error(cs, DIAG_SEMA, line,
                             "Subroutine '%s' defined with 0 params, called earlier with %u",
                             g->name, g->arity);
                    return 0;
                }
                g->arity = 0;
                g->has_arity = 1;
            }
            if (!expect_eol(cs)) return 0;
            continue;
        }

        /* [type [*len]] FUNCTION name (params) */
        if (cur(cs)->kind == KW_FUNCTION || is_typed_function_header(cs)) {
            FnType rtype = TY_VOID;
            uint16_t fn_char_len = 1;
            const char *fname;
            int16_t ret_sym;
            uint8_t explicit_ret = 0;

            if (stmt_label != 0) {
                fn_error(cs, DIAG_SYNTAX, line, "FUNCTION header cannot carry a statement label");
                return 0;
            }
            if (cur(cs)->kind != KW_FUNCTION) {
                if (!parse_type_spec(cs, &rtype)) return 0;
                if (rtype == TY_CHAR) {
                    if (!parse_char_len_spec(cs, &fn_char_len, 0, line)) return 0;
                }
                explicit_ret = 1;
            }
            if (!expect(cs, KW_FUNCTION, "FUNCTION")) return 0;
            if (cur(cs)->kind != TOK_IDENT) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected FUNCTION name");
                return 0;
            }
            fname = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (!explicit_ret) {
                rtype = sym_implicit_type(cs, fname);
            }
            if (!begin_program_unit(cs, GLOB_FUNC, fname, explicit_ret ? rtype : TY_VOID, line)) {
                return 0;
            }
            ret_sym = sym_declare(cs, cs->unit_name, rtype, SC_RETVAL, explicit_ret, line);
            if (ret_sym < 0) return 0;
            if (rtype == TY_CHAR) {
                cs->syms[ret_sym].char_len = fn_char_len;
                cs->syms[ret_sym].elem_size = fn_char_len;
                cs->globals[cs->unit_global_idx].ret_char_len = fn_char_len;
            }
            if (!parse_param_list(cs, line)) return 0;
            if (!expect_eol(cs)) return 0;
            continue;
        }

        /* Implicit main PROGRAM if source begins directly with declarations/statements */
        if (!cs->in_unit) {
            if (!begin_program_unit(cs, GLOB_MAIN, "MAIN", TY_VOID, line)) return 0;
        }

        /* Register label inside active unit */
        if (stmt_label != 0) {
            if (!lbl_define(cs, stmt_label, line)) return 0;
        }

        if (cur(cs)->kind == KW_END &&
            !(peek(cs, 1)->kind == TOK_IDENT &&
              strcmp(fn_pool_str(cs, peek(cs, 1)->str_off), "FILE") == 0 &&
              peek(cs, 2)->kind != TOK_EOL)) {
            advance(cs);
            if (stmt_label != 0 && cs->ctrl_depth > 0) {
                fn_error(cs, DIAG_SEMA, line, "END statement cannot terminate a DO loop");
                return 0;
            }
            if ((cs->unit_kind == GLOB_MAIN && match(cs, KW_PROGRAM)) ||
                (cs->unit_kind == GLOB_SUB  && match(cs, KW_SUBROUTINE)) ||
                (cs->unit_kind == GLOB_FUNC && match(cs, KW_FUNCTION)) ||
                (cs->unit_kind == GLOB_BLOCKDATA && match(cs, KW_BLOCK))) {
                if (cs->unit_kind == GLOB_BLOCKDATA) match(cs, KW_DATA);
            }
            if (cur(cs)->kind == TOK_IDENT) {
                const char *ename = fn_pool_str(cs, cur(cs)->str_off);
                if (strcmp(ename, cs->unit_name) != 0) {
                    fn_error(cs, DIAG_SEMA, line,
                             "END name '%s' does not match unit '%s'", ename, cs->unit_name);
                    return 0;
                }
                advance(cs);
            }
            if (!expect_eol(cs)) return 0;
            if (!cs->in_exec_part && !sema_validate_specs(cs, line)) return 0;
            if (!sema_finalize_unit(cs, line)) return 0;
            if (!cs->check_only && !cg_emit_unit(cs)) return 0;
            cs->total_units++;
            fn_reset_unit(cs);
            cs->str_pool_used = 0;
            continue;
        }

        if (match(cs, KW_FORMAT)) {
            int16_t fidx = -1;
            int16_t lidx;
            const char *raw_spec;
            if (stmt_label == 0) {
                fn_error(cs, DIAG_SEMA, line, "FORMAT statement requires a statement label");
                return 0;
            }
            lidx = lbl_get_or_add(cs, stmt_label);
            if (lidx >= 0) {
                if (cs->labels[lidx].is_exec_target) {
                    fn_error(cs, DIAG_SEMA, line,
                             "FORMAT label %s cannot be target of GOTO or DO",
                             fn_fmt_i32((int32_t)stmt_label));
                    return 0;
                }
                cs->labels[lidx].is_format = 1;
            }
            if (cur(cs)->kind != TOK_STRING) {
                fn_error(cs, DIAG_SYNTAX, line, "Expected '(...)' specification after FORMAT");
                return 0;
            }
            raw_spec = fn_pool_str(cs, cur(cs)->str_off);
            advance(cs);
            if (!compile_format_spec(cs, raw_spec, stmt_label, line, &fidx)) return 0;
            if (!expect_eol(cs)) return 0;
            continue;
        }

        if (!cs->in_exec_part) {
            int spec_rc = parse_spec_stmt(cs);
            if (spec_rc == 0) return 0;
            if (spec_rc == 1) {
                if (stmt_label != 0) {
                    fn_error(cs, DIAG_SEMA, line, "Specification statement cannot carry a label");
                    return 0;
                }
                continue;
            }
            if (!sema_validate_specs(cs, line)) return 0;
            cs->in_exec_part = 1;
        } else {
            TokenKind k = cur(cs)->kind;
            if (match(cs, KW_DATA)) {
                if (stmt_label != 0) {
                    fn_error(cs, DIAG_SEMA, line, "DATA statement cannot carry a label");
                    return 0;
                }
                if (!parse_data_stmt(cs, line)) return 0;
                continue;
            }
            if (k == KW_INTEGER || k == KW_REAL || k == KW_LOGICAL || k == KW_CHARACTER ||
                k == KW_DOUBLE || k == KW_COMPLEX || k == KW_DIMENSION || k == KW_PARAMETER ||
                k == KW_COMMON || k == KW_EQUIVALENCE || k == KW_IMPLICIT ||
                k == KW_EXTERNAL || k == KW_INTRINSIC || k == KW_SAVE) {
                fn_error(cs, DIAG_SEMA, line,
                         "Specification statement must precede all executable statements");
                return 0;
            }
        }

        if (cs->unit_kind == GLOB_BLOCKDATA) {
            fn_error(cs, DIAG_SEMA, line,
                     "Executable statements are illegal inside BLOCK DATA");
            return 0;
        }

        {
            int16_t root_nd = -1;
            (void)pre_node_count;
            if (!parse_exec_stmt(cs, &root_nd)) return 0;
            if (root_nd >= 0) {
                last_kind = cs->nodes[root_nd].kind;
                if (cs->stmt_count >= FN_MAX_STMTS) {
                    fn_error(cs, DIAG_LIMIT, line, "Unit exceeds %u statements", FN_MAX_STMTS);
                    return 0;
                }
                cs->stmts[cs->stmt_count].node = root_nd;
                cs->stmts[cs->stmt_count].label = stmt_label;
                cs->stmt_count++;
            }
        }
        cs->unit_stmt_count++;

        if (!close_matching_do_loops(cs, stmt_label, last_kind, line)) return 0;
    }

    if (rc < 0 || cs->diag_kind != DIAG_NONE) {
        return 0;
    }
    if (cs->in_unit) {
        fn_error(cs, DIAG_SYNTAX, lx->phys_line, "Unexpected EOF: missing END statement");
        return 0;
    }
    if (cs->total_units == 0) {
        fn_error(cs, DIAG_SYNTAX, lx->phys_line, "Empty Fortran source file");
        return 0;
    }
    return sema_finalize_program(cs);
}
