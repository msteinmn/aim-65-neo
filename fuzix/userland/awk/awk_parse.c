#include "awk.h"
#include <stdlib.h>
#include <string.h>

static awk_token_t g_tok;
static int         g_cur_func = -1; /* >=0 when parsing function body */
static int         g_no_gt = 0;     /* 1 inside print/printf expr list (so '>' is redirection) */
static int         g_parse_depth = 0;

/* Loop break/continue patch stack */
typedef struct {
    int break_pcs[8];
    int nbreaks;
    int cont_pcs[8];
    int nconts;
    int is_forin;
} loop_ctx_t;

static loop_ctx_t g_loops[AWK_MAX_LOOPS];
static int        g_nloops = 0;

/* L-value descriptor for assignment / ++ / -- / sub() */
enum {
    LV_NONE = 0,
    LV_SYM,
    LV_FIELD,
    LV_ARR
};

typedef struct {
    int kind;
    int sym_idx; /* for LV_SYM or LV_ARR (negative for local var) */
    int code_start;
} lval_t;

static void copy_name(char *dst, size_t cap, const char *src)
{
    size_t n = strlen(src);
    if (n >= cap)
        n = cap - 1;
    memcpy(dst, src, n);
    dst[n] = '\0';
}

/* Workaround for Calypsi 5.19 ICE (Translator/Compiler/EBK/Support.hs:67,
 * see calypsi/CompilerBugs/bug7_ebk_ice.c): use a macro instead of a static wrapper. */
#define advance() awk_lex_next(&g_tok)

static void skip_nl(void)
{
    while (g_tok.kind == TOK_NL)
        advance();
}

static void skip_seps(void)
{
    while (g_tok.kind == TOK_NL || g_tok.kind == TOK_SEMI)
        advance();
}

static void expect(awk_tok_t k, const char *msg)
{
    if (g_tok.kind != k)
        awk_die(msg);
    advance();
}

static int emit(unsigned char op, int a, int b)
{
    int pc = g_ncode;
    if (g_ncode >= AWK_MAX_CODE)
        awk_die("program bytecode overflow");
    g_code[g_ncode].op = (uint8_t)op;
    g_code[g_ncode].a = (int16_t)a;
    g_code[g_ncode].b = (int8_t)b;
    g_ncode++;
    return pc;
}

static int add_const_num(awk_num_t n)
{
    int i;
    for (i = 0; i < g_nconsts; i++) {
        if (g_consts[i].is_num && AWK_CMP(g_consts[i].num, n) == 0)
            return i;
    }
    if (g_nconsts >= AWK_MAX_CONSTS)
        awk_die("constant pool overflow");
    g_consts[g_nconsts].is_num = 1;
    g_consts[g_nconsts].num = n;
    g_consts[g_nconsts].str = NULL;
    g_consts[g_nconsts].len = 0;
    return g_nconsts++;
}

static int add_const_str(const char *s, size_t len)
{
    int i;
    for (i = 0; i < g_nconsts; i++) {
        if (!g_consts[i].is_num && g_consts[i].len == len &&
            (len == 0 || memcmp(g_consts[i].str, s, len) == 0))
            return i;
    }
    if (g_nconsts >= AWK_MAX_CONSTS)
        awk_die("constant pool overflow");
    g_consts[g_nconsts].is_num = 0;
    g_consts[g_nconsts].num = AWK_I32_TO_N(0);
    g_consts[g_nconsts].str = awk_xstrndup(s, len);
    g_consts[g_nconsts].len = len;
    return g_nconsts++;
}

/* Resolve variable name: negative index -(slot+1) if local parameter, else global sym idx. */
static int resolve_var(const char *name)
{
    if (g_cur_func >= 0) {
        const awk_func_t *fn = &g_funcs[g_cur_func];
        int i;
        for (i = 0; i < fn->nparams; i++) {
            if (strcmp(fn->params[i], name) == 0)
                return -(i + 1);
        }
    }
    return sym_find_or_add(name);
}

static int lookup_builtin_fn(const char *name)
{
    if (strcmp(name, "length") == 0)  return FN_LENGTH;
    if (strcmp(name, "substr") == 0)  return FN_SUBSTR;
    if (strcmp(name, "index") == 0)   return FN_INDEX;
    if (strcmp(name, "split") == 0)   return FN_SPLIT;
    if (strcmp(name, "match") == 0)   return FN_MATCH;
    if (strcmp(name, "tolower") == 0) return FN_TOLOWER;
    if (strcmp(name, "toupper") == 0) return FN_TOUPPER;
    if (strcmp(name, "sprintf") == 0) return FN_SPRINTF;
    if (strcmp(name, "int") == 0)     return FN_INT;
    if (strcmp(name, "sqrt") == 0)    return FN_SQRT;
    if (strcmp(name, "sin") == 0)     return FN_SIN;
    if (strcmp(name, "cos") == 0)     return FN_COS;
    if (strcmp(name, "atan2") == 0)   return FN_ATAN2;
    if (strcmp(name, "exp") == 0)     return FN_EXP;
    if (strcmp(name, "log") == 0)     return FN_LOG;
    if (strcmp(name, "rand") == 0)    return FN_RAND;
    if (strcmp(name, "srand") == 0)   return FN_SRAND;
    if (strcmp(name, "close") == 0)   return FN_CLOSE;
    if (strcmp(name, "system") == 0)  return FN_SYSTEM;
    return 0;
}

static int find_or_add_func(const char *name)
{
    int i;
    for (i = 0; i < g_nfuncs; i++) {
        if (strcmp(g_funcs[i].name, name) == 0)
            return i;
    }
    if (g_nfuncs >= AWK_MAX_FUNCS)
        awk_die("too many functions");
    i = g_nfuncs++;
    memset(&g_funcs[i], 0, sizeof(g_funcs[i]));
    copy_name(g_funcs[i].name, AWK_MAX_NAME, name);
    g_funcs[i].addr = -1;
    return i;
}

static void parse_expr(void);
static void parse_stmt(void);

static int is_assign_op(awk_tok_t k)
{
    return k == TOK_ASSIGN || k == TOK_ADD_EQ || k == TOK_SUB_EQ ||
           k == TOK_MUL_EQ || k == TOK_DIV_EQ || k == TOK_MOD_EQ || k == TOK_POW_EQ;
}

static unsigned char compound_arith_op(awk_tok_t k)
{
    switch (k) {
    case TOK_ADD_EQ: return OP_ADD;
    case TOK_SUB_EQ: return OP_SUB;
    case TOK_MUL_EQ: return OP_MUL;
    case TOK_DIV_EQ: return OP_DIV;
    case TOK_MOD_EQ: return OP_MOD;
    case TOK_POW_EQ: return OP_POW;
    default:         return OP_NOP;
    }
}

/* Parse multi-subscript index list inside [ ... ], leaving single key string on stack. */
static void parse_subscript(void)
{
    int n = 1;
    int save_no_gt = g_no_gt;
    g_no_gt = 0;
    parse_expr();
    while (g_tok.kind == TOK_COMMA) {
        advance();
        skip_nl();
        parse_expr();
        n++;
    }
    expect(TOK_RBRACK, "expected ']'");
    g_no_gt = save_no_gt;
    if (n > 1)
        emit(OP_JOIN_SUBSEP, n, 0);
}

/* Parse an lvalue or expression for sub/gsub 3rd argument. */
static void parse_sub_call(int is_gsub)
{
    int save_no_gt = g_no_gt;
    g_no_gt = 0;
    expect(TOK_LPAREN, "expected '(' after sub/gsub");
    /* 1st arg: regex or expr */
    if (g_tok.kind == TOK_SLASH || g_tok.kind == TOK_DIV_EQ) {
        awk_lex_rescan_regex(&g_tok);
        emit(OP_PUSH_STR, add_const_str(g_tok.text, g_tok.len), 0);
        advance();
    } else {
        parse_expr();
    }
    expect(TOK_COMMA, "expected ',' in sub/gsub");
    skip_nl();
    /* 2nd arg: replacement */
    parse_expr();
    /* Optional 3rd arg: target lvalue (default $0) */
    if (g_tok.kind == TOK_COMMA) {
        advance();
        skip_nl();
        if (g_tok.kind == TOK_DOLLAR) {
            advance();
            parse_expr();
            expect(TOK_RPAREN, "expected ')' after sub/gsub");
            emit(OP_SUB_GSUB, 0, (is_gsub ? 16 : 0) | 2);
        } else if (g_tok.kind == TOK_IDENT) {
            char vname[AWK_MAX_NAME];
            int sid;
            copy_name(vname, sizeof(vname), g_tok.text);
            advance();
            if (g_tok.kind == TOK_LBRACK) {
                sid = sym_find_or_add(vname);
                g_syms[sid].is_arr = 1;
                advance();
                parse_subscript();
                expect(TOK_RPAREN, "expected ')' after sub/gsub");
                emit(OP_SUB_GSUB, sid, (is_gsub ? 16 : 0) | 3);
            } else {
                sid = resolve_var(vname);
                expect(TOK_RPAREN, "expected ')' after sub/gsub");
                emit(OP_SUB_GSUB, sid, (is_gsub ? 16 : 0) | 1);
            }
        } else {
            awk_die("invalid 3rd argument to sub/gsub");
        }
    } else {
        expect(TOK_RPAREN, "expected ')' after sub/gsub");
        emit(OP_SUB_GSUB, 0, (is_gsub ? 16 : 0) | 0);
    }
    g_no_gt = save_no_gt;
}

static void parse_primary(int *is_lval_out, lval_t *lv_out);
static void parse_unary(void);

static int can_start_concat(awk_tok_t k)
{
    return k == TOK_NUM || k == TOK_STR || k == TOK_IDENT ||
           k == TOK_LPAREN || k == TOK_DOLLAR || k == TOK_BANG ||
           k == TOK_INC || k == TOK_DEC || k == TOK_GETLINE;
}

static void parse_primary(int *is_lval_out, lval_t *lv_out)
{
    if (is_lval_out) *is_lval_out = 0;

    if (g_tok.kind == TOK_SLASH || g_tok.kind == TOK_DIV_EQ) {
        /* Standalone /regex/ matches $0 */
        awk_lex_rescan_regex(&g_tok);
        emit(OP_PUSH_NUM, add_const_num(AWK_I32_TO_N(0)), 0);
        emit(OP_LOAD_FIELD, 0, 0);
        emit(OP_PUSH_STR, add_const_str(g_tok.text, g_tok.len), 0);
        emit(OP_MATCH, 0, 0);
        advance();
        return;
    }

    if (g_tok.kind == TOK_NUM) {
        emit(OP_PUSH_NUM, add_const_num(g_tok.num), 0);
        advance();
        return;
    }

    if (g_tok.kind == TOK_STR) {
        emit(OP_PUSH_STR, add_const_str(g_tok.text, g_tok.len), 0);
        advance();
        return;
    }

    if (g_tok.kind == TOK_LPAREN) {
        int save_no_gt = g_no_gt;
        int n = 1;
        g_no_gt = 0;
        advance();
        skip_nl();
        parse_expr();
        while (g_tok.kind == TOK_COMMA) {
            /* Multi-key tuple for `(a, b) in arr` */
            advance();
            skip_nl();
            parse_expr();
            n++;
        }
        expect(TOK_RPAREN, "expected ')'");
        g_no_gt = save_no_gt;
        if (n > 1)
            emit(OP_JOIN_SUBSEP, n, 0);
        return;
    }

    if (g_tok.kind == TOK_DOLLAR) {
        int start = g_ncode;
        advance();
        parse_unary();
        if (is_lval_out && lv_out) {
            *is_lval_out = 1;
            lv_out->kind = LV_FIELD;
            lv_out->sym_idx = 0;
            lv_out->code_start = start;
        }
        emit(OP_LOAD_FIELD, 0, 0);
        return;
    }

    if (g_tok.kind == TOK_GETLINE) {
        advance();
        if (g_tok.kind == TOK_IDENT) {
            int sid = resolve_var(g_tok.text);
            advance();
            emit(OP_GETLINE, 1, sid);
        } else {
            emit(OP_GETLINE, 0, 0);
        }
        return;
    }

    if (g_tok.kind == TOK_IDENT) {
        char name[AWK_MAX_NAME];
        copy_name(name, sizeof(name), g_tok.text);
        advance();

        /* sub() / gsub() special forms */
        if (g_tok.kind == TOK_LPAREN && (strcmp(name, "sub") == 0 || strcmp(name, "gsub") == 0)) {
            parse_sub_call(strcmp(name, "gsub") == 0);
            return;
        }

        /* Bare `length` without parens => length($0) */
        if (strcmp(name, "length") == 0 && g_tok.kind != TOK_LPAREN) {
            emit(OP_BUILTIN, FN_LENGTH, 0);
            return;
        }

        /* Function call (builtin or user-defined) */
        if (g_tok.kind == TOK_LPAREN) {
            int bi = lookup_builtin_fn(name);
            int save_no_gt = g_no_gt;
            int nargs = 0;
            g_no_gt = 0;
            advance();
            skip_nl();

            if (bi == FN_SPLIT) {
                /* split(str, arr [, fs]) */
                char aname[AWK_MAX_NAME];
                int asid;
                parse_expr();
                expect(TOK_COMMA, "split requires array argument");
                skip_nl();
                if (g_tok.kind != TOK_IDENT)
                    awk_die("split 2nd argument must be array name");
                copy_name(aname, sizeof(aname), g_tok.text);
                asid = sym_find_or_add(aname);
                g_syms[asid].is_arr = 1;
                advance();
                emit(OP_PUSH_NUM, add_const_num(AWK_I32_TO_N(asid)), 0);
                nargs = 2;
                if (g_tok.kind == TOK_COMMA) {
                    advance();
                    skip_nl();
                    if (g_tok.kind == TOK_SLASH || g_tok.kind == TOK_DIV_EQ) {
                        awk_lex_rescan_regex(&g_tok);
                        emit(OP_PUSH_STR, add_const_str(g_tok.text, g_tok.len), 0);
                        advance();
                    } else {
                        parse_expr();
                    }
                    nargs = 3;
                }
                expect(TOK_RPAREN, "expected ')' after split");
                g_no_gt = save_no_gt;
                emit(OP_BUILTIN, FN_SPLIT, nargs);
                return;
            }

            if (g_tok.kind != TOK_RPAREN) {
                for (;;) {
                    if (bi == FN_MATCH && nargs == 1 &&
                        (g_tok.kind == TOK_SLASH || g_tok.kind == TOK_DIV_EQ)) {
                        awk_lex_rescan_regex(&g_tok);
                        emit(OP_PUSH_STR, add_const_str(g_tok.text, g_tok.len), 0);
                        advance();
                    } else if (bi == FN_LENGTH && nargs == 0 && g_tok.kind == TOK_IDENT) {
                        /* Check if length(arr) where arr is known array */
                        int sidx = sym_find(g_tok.text);
                        if (sidx >= 0 && g_syms[sidx].is_arr) {
                            /* Peek after ident via simple parse: if followed by ')' */
                            char tnm[AWK_MAX_NAME];
                            copy_name(tnm, sizeof(tnm), g_tok.text);
                            advance();
                            if (g_tok.kind == TOK_RPAREN) {
                                /* Special negative flag: nargs = -1 - sidx means array length */
                                expect(TOK_RPAREN, "expected ')'");
                                g_no_gt = save_no_gt;
                                emit(OP_BUILTIN, FN_LENGTH, -(sidx + 1));
                                return;
                            }
                            /* Not bare array name (e.g. arr[i]): handle index or op */
                            if (g_tok.kind == TOK_LBRACK) {
                                advance();
                                parse_subscript();
                                emit(OP_LOAD_ARR, sidx, 0);
                            } else {
                                emit(OP_LOAD_SYM, sidx, 0);
                            }
                            nargs++;
                            if (g_tok.kind == TOK_COMMA) { advance(); skip_nl(); continue; }
                            break;
                        }
                        parse_expr();
                    } else {
                        parse_expr();
                    }
                    nargs++;
                    if (g_tok.kind != TOK_COMMA)
                        break;
                    advance();
                    skip_nl();
                }
            }
            expect(TOK_RPAREN, "expected ')' in function call");
            g_no_gt = save_no_gt;

            if (bi > 0) {
                emit(OP_BUILTIN, bi, nargs);
            } else {
                int fid = find_or_add_func(name);
                emit(OP_CALL, fid, nargs);
            }
            return;
        }

        /* Array element: name[expr...] */
        if (g_tok.kind == TOK_LBRACK) {
            int sid = sym_find_or_add(name);
            int start = g_ncode;
            g_syms[sid].is_arr = 1;
            advance();
            parse_subscript();
            if (is_lval_out && lv_out) {
                *is_lval_out = 1;
                lv_out->kind = LV_ARR;
                lv_out->sym_idx = sid;
                lv_out->code_start = start;
            }
            emit(OP_LOAD_ARR, sid, 0);
            return;
        }

        /* Scalar variable */
        {
            int sid = resolve_var(name);
            int start = g_ncode;
            if (is_lval_out && lv_out) {
                *is_lval_out = 1;
                lv_out->kind = LV_SYM;
                lv_out->sym_idx = sid;
                lv_out->code_start = start;
            }
            emit(OP_LOAD_SYM, sid, 0);
            return;
        }
    }

    awk_die("unexpected token in expression");
}

static void emit_inc_dec(const lval_t *lv, int delta, int is_post)
{
    int flags = (delta < 0 ? -1 : 1) | (is_post ? 2 : 0);
    /* Remove the trailing LOAD emitted by parse_primary */
    g_ncode--;
    if (lv->kind == LV_SYM) {
        emit(OP_INC_SYM, lv->sym_idx, flags);
    } else if (lv->kind == LV_FIELD) {
        emit(OP_INC_FIELD, 0, flags);
    } else if (lv->kind == LV_ARR) {
        emit(OP_INC_ARR, lv->sym_idx, flags);
    } else {
        awk_die("invalid ++/-- operand");
    }
}

static void parse_postfix(int *is_lval_out, lval_t *lv_out)
{
    int is_lv = 0;
    lval_t lv;
    lv.kind = LV_NONE;
    lv.sym_idx = 0;
    lv.code_start = g_ncode;

    parse_primary(&is_lv, &lv);
    if (g_tok.kind == TOK_INC || g_tok.kind == TOK_DEC) {
        int delta = (g_tok.kind == TOK_INC) ? 1 : -1;
        if (!is_lv)
            awk_die("cannot increment/decrement rvalue");
        advance();
        emit_inc_dec(&lv, delta, 1);
        if (is_lval_out) *is_lval_out = 0;
        return;
    }
    if (is_lval_out) *is_lval_out = is_lv;
    if (lv_out) *lv_out = lv;
}

static void parse_power(void);

static void parse_unary(void)
{
    if (g_tok.kind == TOK_PLUS) {
        advance();
        parse_unary();
        emit(OP_POS, 0, 0);
        return;
    }
    if (g_tok.kind == TOK_MINUS) {
        advance();
        parse_unary();
        emit(OP_NEG, 0, 0);
        return;
    }
    if (g_tok.kind == TOK_BANG) {
        advance();
        parse_unary();
        emit(OP_NOT, 0, 0);
        return;
    }
    if (g_tok.kind == TOK_INC || g_tok.kind == TOK_DEC) {
        int delta = (g_tok.kind == TOK_INC) ? 1 : -1;
        int is_lv = 0;
        lval_t lv;
        advance();
        parse_primary(&is_lv, &lv);
        if (!is_lv)
            awk_die("invalid prefix ++/-- target");
        emit_inc_dec(&lv, delta, 0);
        return;
    }
    parse_postfix(NULL, NULL);
}

static void parse_power(void)
{
    parse_unary();
    if (g_tok.kind == TOK_CARET) {
        advance();
        parse_power(); /* right-associative */
        emit(OP_POW, 0, 0);
    }
}

static void parse_mul(void)
{
    parse_power();
    while (g_tok.kind == TOK_STAR || g_tok.kind == TOK_SLASH || g_tok.kind == TOK_PERCENT) {
        awk_tok_t op = g_tok.kind;
        advance();
        parse_power();
        emit(op == TOK_STAR ? OP_MUL : op == TOK_SLASH ? OP_DIV : OP_MOD, 0, 0);
    }
}

static void parse_add(void)
{
    parse_mul();
    while (g_tok.kind == TOK_PLUS || g_tok.kind == TOK_MINUS) {
        awk_tok_t op = g_tok.kind;
        advance();
        parse_mul();
        emit(op == TOK_PLUS ? OP_ADD : OP_SUB, 0, 0);
    }
}

static void parse_concat(void)
{
    parse_add();
    while (can_start_concat(g_tok.kind)) {
        parse_add();
        emit(OP_CONCAT, 0, 0);
    }
}

static void parse_rel(void)
{
    parse_concat();
    while (g_tok.kind == TOK_EQ || g_tok.kind == TOK_NE ||
           g_tok.kind == TOK_LT || g_tok.kind == TOK_LE ||
           g_tok.kind == TOK_GE || (g_tok.kind == TOK_GT && !g_no_gt)) {
        awk_tok_t op = g_tok.kind;
        advance();
        parse_concat();
        switch (op) {
        case TOK_EQ: emit(OP_EQ, 0, 0); break;
        case TOK_NE: emit(OP_NE, 0, 0); break;
        case TOK_LT: emit(OP_LT, 0, 0); break;
        case TOK_LE: emit(OP_LE, 0, 0); break;
        case TOK_GT: emit(OP_GT, 0, 0); break;
        case TOK_GE: emit(OP_GE, 0, 0); break;
        default: break;
        }
    }
}

static void parse_match(void)
{
    parse_rel();
    while (g_tok.kind == TOK_TILDE || g_tok.kind == TOK_NTILDE) {
        awk_tok_t op = g_tok.kind;
        advance();
        if (g_tok.kind == TOK_SLASH || g_tok.kind == TOK_DIV_EQ) {
            awk_lex_rescan_regex(&g_tok);
            emit(OP_PUSH_STR, add_const_str(g_tok.text, g_tok.len), 0);
            advance();
        } else {
            parse_rel();
        }
        emit(op == TOK_TILDE ? OP_MATCH : OP_NMATCH, 0, 0);
    }
}

static void parse_in(void)
{
    parse_match();
    while (g_tok.kind == TOK_IN) {
        int sid;
        advance();
        if (g_tok.kind != TOK_IDENT)
            awk_die("expected array name after 'in'");
        sid = sym_find_or_add(g_tok.text);
        g_syms[sid].is_arr = 1;
        advance();
        emit(OP_IN_ARR, sid, 0);
    }
}

static void parse_and(void)
{
    parse_in();
    while (g_tok.kind == TOK_AND) {
        int jpc;
        advance();
        skip_nl();
        jpc = emit(OP_AND_SHORT, 0, 0);
        parse_in();
        emit(OP_NOT, 0, 0);
        emit(OP_NOT, 0, 0);
        g_code[jpc].a = (short)g_ncode;
    }
}

static void parse_or(void)
{
    parse_and();
    while (g_tok.kind == TOK_OR) {
        int jpc;
        advance();
        skip_nl();
        jpc = emit(OP_OR_SHORT, 0, 0);
        parse_and();
        emit(OP_NOT, 0, 0);
        emit(OP_NOT, 0, 0);
        g_code[jpc].a = (short)g_ncode;
    }
}

static void parse_ternary(void)
{
    parse_or();
    if (g_tok.kind == TOK_QUEST) {
        int jf, je;
        advance();
        skip_nl();
        jf = emit(OP_JMP_FALSE, 0, 0);
        parse_expr();
        je = emit(OP_JMP, 0, 0);
        expect(TOK_COLON, "expected ':' in ternary expression");
        skip_nl();
        g_code[jf].a = (short)g_ncode;
        parse_expr();
        g_code[je].a = (short)g_ncode;
    }
}

/* Assignment: check if a simple lvalue precedes = / += / -= / *= / /= / %= / ^= */
static void parse_expr(void)
{
    int start_pc = g_ncode;
    int saved_load_idx = -1;
    unsigned char saved_load_op = OP_NOP;
    int saved_sym = 0;

    if (++g_parse_depth > 20)
        awk_die("expression nesting too deep");

    parse_ternary();

    if (is_assign_op(g_tok.kind)) {
        awk_tok_t aop = g_tok.kind;
        /* Verify the last instruction emitted was a LOAD of a variable, field, or array elem */
        if (g_ncode > start_pc) {
            saved_load_idx = g_ncode - 1;
            saved_load_op = g_code[saved_load_idx].op;
            saved_sym = g_code[saved_load_idx].a;
        }
        if (saved_load_op != OP_LOAD_SYM && saved_load_op != OP_LOAD_FIELD &&
            saved_load_op != OP_LOAD_ARR) {
            awk_die("invalid assignment target");
        }
        advance();
        skip_nl();

        if (aop == TOK_ASSIGN) {
            /* Strip the trailing LOAD; leave field index or array key on stack */
            g_ncode--;
            parse_expr();
            if (saved_load_op == OP_LOAD_SYM)
                emit(OP_STORE_SYM, saved_sym, 0);
            else if (saved_load_op == OP_LOAD_FIELD)
                emit(OP_STORE_FIELD, 0, 0);
            else
                emit(OP_STORE_ARR, saved_sym, 0);
        } else {
            /* Compound assignment: keep index/key duplicated for LOAD + STORE */
            unsigned char op = compound_arith_op(aop);
            if (saved_load_op == OP_LOAD_SYM) {
                /* Stack has [old_val] */
                parse_expr();
                emit(op, 0, 0);
                emit(OP_STORE_SYM, saved_sym, 0);
            } else {
                /* Strip LOAD -> stack has [idx_or_key]; DUP, LOAD, rhs, op, STORE */
                g_ncode--;
                emit(OP_DUP, 0, 0);
                emit(saved_load_op, saved_sym, 0);
                parse_expr();
                emit(op, 0, 0);
                emit(saved_load_op == OP_LOAD_FIELD ? OP_STORE_FIELD : OP_STORE_ARR,
                     saved_sym, 0);
            }
        }
    }

    g_parse_depth--;
}

static void push_loop(int is_forin)
{
    if (g_nloops >= AWK_MAX_LOOPS)
        awk_die("loop nesting too deep");
    memset(&g_loops[g_nloops], 0, sizeof(loop_ctx_t));
    g_loops[g_nloops].is_forin = is_forin;
    g_nloops++;
}

static void pop_loop(int cont_target, int break_target)
{
    loop_ctx_t *lc = &g_loops[--g_nloops];
    int i;
    for (i = 0; i < lc->nconts; i++)
        g_code[lc->cont_pcs[i]].a = (short)cont_target;
    for (i = 0; i < lc->nbreaks; i++)
        g_code[lc->break_pcs[i]].a = (short)break_target;
}

static void parse_block(void)
{
    expect(TOK_LBRACE, "expected '{'");
    skip_seps();
    while (g_tok.kind != TOK_RBRACE && g_tok.kind != TOK_EOF) {
        parse_stmt();
        skip_seps();
    }
    expect(TOK_RBRACE, "expected '}'");
}

static int is_stmt_end(awk_tok_t k)
{
    return k == TOK_NL || k == TOK_SEMI || k == TOK_RBRACE || k == TOK_EOF || k == TOK_ELSE;
}

static void parse_print_stmt(int is_printf)
{
    int nargs = 0;
    int redir = 0;
    int save_no_gt = g_no_gt;

    advance(); /* consume print / printf */
    g_no_gt = 1;

    if (!is_stmt_end(g_tok.kind) && g_tok.kind != TOK_GT &&
        g_tok.kind != TOK_APPEND && g_tok.kind != TOK_PIPE) {
        for (;;) {
            parse_expr();
            nargs++;
            if (g_tok.kind != TOK_COMMA)
                break;
            advance();
            skip_nl();
        }
    }

    g_no_gt = save_no_gt;

    if (g_tok.kind == TOK_GT || g_tok.kind == TOK_APPEND) {
        redir = (g_tok.kind == TOK_GT) ? 1 : 2;
        advance();
        parse_expr();
    } else if (g_tok.kind == TOK_PIPE) {
        awk_die("print pipe '|' is not supported");
    }

    if (is_printf && nargs < 1)
        awk_die("printf requires a format string");

    emit(is_printf ? OP_PRINTF : OP_PRINT, nargs, redir);
}

static void parse_stmt(void)
{
    if (++g_parse_depth > 20)
        awk_die("statement nesting too deep");

    if (g_tok.kind == TOK_SEMI || g_tok.kind == TOK_NL) {
        advance();
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_LBRACE) {
        parse_block();
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_IF) {
        int jf, je;
        advance();
        expect(TOK_LPAREN, "expected '(' after if");
        parse_expr();
        expect(TOK_RPAREN, "expected ')' after if condition");
        skip_nl();
        jf = emit(OP_JMP_FALSE, 0, 0);
        parse_stmt();
        skip_seps();
        if (g_tok.kind == TOK_ELSE) {
            je = emit(OP_JMP, 0, 0);
            g_code[jf].a = (short)g_ncode;
            advance();
            skip_nl();
            parse_stmt();
            g_code[je].a = (short)g_ncode;
        } else {
            g_code[jf].a = (short)g_ncode;
        }
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_WHILE) {
        int loop_start = g_ncode;
        int jf;
        advance();
        expect(TOK_LPAREN, "expected '(' after while");
        parse_expr();
        expect(TOK_RPAREN, "expected ')' after while condition");
        skip_nl();
        jf = emit(OP_JMP_FALSE, 0, 0);
        push_loop(0);
        parse_stmt();
        emit(OP_JMP, loop_start, 0);
        g_code[jf].a = (short)g_ncode;
        pop_loop(loop_start, g_ncode);
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_DO) {
        int loop_start = g_ncode;
        int cond_pc;
        advance();
        skip_nl();
        push_loop(0);
        parse_stmt();
        skip_seps();
        expect(TOK_WHILE, "expected 'while' after do body");
        expect(TOK_LPAREN, "expected '(' after while");
        cond_pc = g_ncode;
        parse_expr();
        expect(TOK_RPAREN, "expected ')' after do-while condition");
        emit(OP_JMP_TRUE, loop_start, 0);
        pop_loop(cond_pc, g_ncode);
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_FOR) {
        advance();
        expect(TOK_LPAREN, "expected '(' after for");
        /* Detect `for (var in arr)` vs C-style `for (init; cond; step)` */
        if (g_tok.kind == TOK_IDENT) {
            char vname[AWK_MAX_NAME];
            int saved_pc = g_ncode;
            copy_name(vname, sizeof(vname), g_tok.text);
            advance();
            if (g_tok.kind == TOK_IN) {
                int vsid = resolve_var(vname);
                int asid;
                int next_pc, end_pc;
                advance();
                if (g_tok.kind != TOK_IDENT)
                    awk_die("expected array name in for-in");
                asid = sym_find_or_add(g_tok.text);
                g_syms[asid].is_arr = 1;
                advance();
                expect(TOK_RPAREN, "expected ')' after for-in");
                skip_nl();
                emit(OP_FORIN_INIT, asid, vsid);
                next_pc = emit(OP_FORIN_NEXT, 0, 0);
                push_loop(1);
                parse_stmt();
                emit(OP_JMP, next_pc, 0);
                end_pc = g_ncode;
                g_code[next_pc].a = (int16_t)end_pc;
                pop_loop(next_pc, end_pc);
                emit(OP_FORIN_END, 0, 0);
                g_parse_depth--;
                return;
            }
            /* Not for-in: parse rest of init expression starting from saved ident */
            if (g_tok.kind == TOK_LBRACK) {
                int sid = sym_find_or_add(vname);
                g_syms[sid].is_arr = 1;
                advance();
                parse_subscript();
                emit(OP_LOAD_ARR, sid, 0);
            } else {
                emit(OP_LOAD_SYM, resolve_var(vname), 0);
            }
            /* Handle assignment or postfix on that ident */
            if (g_tok.kind == TOK_INC || g_tok.kind == TOK_DEC) {
                int delta = (g_tok.kind == TOK_INC) ? 1 : -1;
                unsigned char lop = g_code[g_ncode - 1].op;
                int lsym = g_code[g_ncode - 1].a;
                g_ncode--;
                advance();
                emit(lop == OP_LOAD_ARR ? OP_INC_ARR : OP_INC_SYM, lsym, (delta < 0 ? -1 : 1) | 2);
            } else if (is_assign_op(g_tok.kind)) {
                awk_tok_t aop = g_tok.kind;
                unsigned char lop = g_code[g_ncode - 1].op;
                int lsym = g_code[g_ncode - 1].a;
                advance();
                skip_nl();
                if (aop == TOK_ASSIGN) {
                    g_ncode--;
                    parse_expr();
                    emit(lop == OP_LOAD_ARR ? OP_STORE_ARR : OP_STORE_SYM, lsym, 0);
                } else {
                    unsigned char op = compound_arith_op(aop);
                    if (lop == OP_LOAD_SYM) {
                        parse_expr();
                        emit(op, 0, 0);
                        emit(OP_STORE_SYM, lsym, 0);
                    } else {
                        g_ncode--;
                        emit(OP_DUP, 0, 0);
                        emit(OP_LOAD_ARR, lsym, 0);
                        parse_expr();
                        emit(op, 0, 0);
                        emit(OP_STORE_ARR, lsym, 0);
                    }
                }
            }
            if (g_ncode > saved_pc)
                emit(OP_POP, 0, 0);
        } else if (g_tok.kind != TOK_SEMI) {
            parse_expr();
            emit(OP_POP, 0, 0);
        }

        expect(TOK_SEMI, "expected ';' after for init");
        skip_nl();

        {
            int cond_pc = g_ncode;
            int jf = -1;
            int jbody, step_pc, body_pc, end_pc;

            if (g_tok.kind != TOK_SEMI) {
                parse_expr();
                jf = emit(OP_JMP_FALSE, 0, 0);
            }
            expect(TOK_SEMI, "expected ';' after for condition");
            skip_nl();

            jbody = emit(OP_JMP, 0, 0);
            step_pc = g_ncode;
            if (g_tok.kind != TOK_RPAREN) {
                parse_expr();
                emit(OP_POP, 0, 0);
            }
            emit(OP_JMP, cond_pc, 0);
            expect(TOK_RPAREN, "expected ')' after for header");
            skip_nl();

            body_pc = g_ncode;
            g_code[jbody].a = (short)body_pc;
            push_loop(0);
            parse_stmt();
            emit(OP_JMP, step_pc, 0);
            end_pc = g_ncode;
            if (jf >= 0)
                g_code[jf].a = (short)end_pc;
            pop_loop(step_pc, end_pc);
        }
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_BREAK) {
        loop_ctx_t *lc;
        advance();
        if (g_nloops <= 0)
            awk_die("break outside loop");
        lc = &g_loops[g_nloops - 1];
        if (lc->nbreaks >= 8)
            awk_die("too many breaks in loop");
        lc->break_pcs[lc->nbreaks++] = emit(OP_JMP, 0, 0);
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_CONTINUE) {
        loop_ctx_t *lc;
        advance();
        if (g_nloops <= 0)
            awk_die("continue outside loop");
        lc = &g_loops[g_nloops - 1];
        if (lc->nconts >= 8)
            awk_die("too many continues in loop");
        lc->cont_pcs[lc->nconts++] = emit(OP_JMP, 0, 0);
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_NEXT) {
        advance();
        emit(OP_NEXT, 0, 0);
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_EXIT) {
        advance();
        if (!is_stmt_end(g_tok.kind)) {
            parse_expr();
            emit(OP_EXIT, 1, 0);
        } else {
            emit(OP_EXIT, 0, 0);
        }
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_RETURN) {
        advance();
        if (!is_stmt_end(g_tok.kind)) {
            parse_expr();
        } else {
            emit(OP_PUSH_UNINIT, 0, 0);
        }
        emit(OP_RET, 0, 0);
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_DELETE) {
        int sid;
        advance();
        if (g_tok.kind != TOK_IDENT)
            awk_die("expected array name after delete");
        sid = sym_find_or_add(g_tok.text);
        g_syms[sid].is_arr = 1;
        advance();
        if (g_tok.kind == TOK_LBRACK) {
            advance();
            parse_subscript();
            emit(OP_DEL_ARR, sid, 0);
        } else {
            emit(OP_DEL_ALL, sid, 0);
        }
        g_parse_depth--;
        return;
    }

    if (g_tok.kind == TOK_PRINT || g_tok.kind == TOK_PRINTF) {
        parse_print_stmt(g_tok.kind == TOK_PRINTF);
        g_parse_depth--;
        return;
    }

    /* Expression statement */
    parse_expr();
    emit(OP_POP, 0, 0);
    g_parse_depth--;
}

static void parse_function_def(void)
{
    int fid;
    awk_func_t *fn;

    advance(); /* consume 'function' */
    if (g_tok.kind != TOK_IDENT)
        awk_die("expected function name");
    fid = find_or_add_func(g_tok.text);
    fn = &g_funcs[fid];
    advance();

    expect(TOK_LPAREN, "expected '(' after function name");
    fn->nparams = 0;
    if (g_tok.kind != TOK_RPAREN) {
        for (;;) {
            if (g_tok.kind != TOK_IDENT)
                awk_die("expected parameter name");
            if (fn->nparams >= AWK_MAX_PARAMS)
                awk_die("too many function parameters");
            copy_name(fn->params[fn->nparams], AWK_MAX_NAME, g_tok.text);
            fn->nparams++;
            advance();
            if (g_tok.kind != TOK_COMMA)
                break;
            advance();
            skip_nl();
        }
    }
    expect(TOK_RPAREN, "expected ')' after parameters");
    skip_nl();

    fn->addr = g_ncode;
    g_cur_func = fid;
    parse_block();
    emit(OP_PUSH_UNINIT, 0, 0);
    emit(OP_RET, 0, 0);
    g_cur_func = -1;
}

void awk_parse_program(const char *src)
{
    awk_lex_init(src);
    advance();
    skip_seps();

    while (g_tok.kind != TOK_EOF) {
        if (g_tok.kind == TOK_FUNCTION) {
            parse_function_def();
            skip_seps();
            continue;
        }

        if (g_nrules >= AWK_MAX_RULES)
            awk_die("too many rules");

        {
            awk_rule_t *r = &g_rules[g_nrules++];
            r->kind = RULE_MAIN;
            r->pat1_addr = -1;
            r->pat2_addr = -1;
            r->act_addr = -1;
            r->in_range = 0;

            if (g_tok.kind == TOK_BEGIN || g_tok.kind == TOK_END) {
                r->kind = (g_tok.kind == TOK_BEGIN) ? RULE_BEGIN : RULE_END;
                advance();
                skip_nl();
                r->act_addr = g_ncode;
                parse_block();
                emit(OP_HALT, 0, 0);
            } else if (g_tok.kind == TOK_LBRACE) {
                r->act_addr = g_ncode;
                parse_block();
                emit(OP_HALT, 0, 0);
            } else {
                r->pat1_addr = g_ncode;
                parse_expr();
                emit(OP_HALT, 0, 0);
                if (g_tok.kind == TOK_COMMA) {
                    r->kind = RULE_RANGE;
                    advance();
                    skip_nl();
                    r->pat2_addr = g_ncode;
                    parse_expr();
                    emit(OP_HALT, 0, 0);
                }
                if (g_tok.kind == TOK_LBRACE) {
                    r->act_addr = g_ncode;
                    parse_block();
                    emit(OP_HALT, 0, 0);
                }
            }
        }
        skip_seps();
    }
}
