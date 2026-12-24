/* Calypsi 5.19 (cc65816) Internal Compiler Error Reproducer (Bug 7)
 *
 * Error:
 *   internal error: Translator/Compiler/EBK/Support.hs:67:9-34:
 *   Irrefutable pattern failed for pattern hd : _
 *
 * Trigger:
 *   cc65816 --core=65816 --code-model=large --data-model=large -O1 -c bug7_ebk_ice.c
 *   (Also reproduces with -O2, --code-model=small, with or without --no-cross-call.)
 *
 * Passes:
 *   cc65816 --core=65816 --code-model=large --data-model=large -O0 -c bug7_ebk_ice.c
 *   cc -std=c99 -Wall -Wextra -Werror -pedantic -c bug7_ebk_ice.c
 *
 * Workaround:
 *   Replace `static void advance(void) { lex_next(&g_tok); }` with
 *   `#define advance() lex_next(&g_tok)`.
 */
#include <stddef.h>

typedef struct {
    int    kind;
    char   text[256];
    size_t len;
} tok_t;

typedef struct {
    char name[20];
    int  addr;
    int  nparams;
    char params[6][20];
} fn_t;

extern fn_t g_funcs[12];
extern void lex_next(tok_t *out);
extern int  emit_op(int op, int a, int b);
extern int  add_str(const char *s, size_t len);
extern int  is_assign(int k);

static tok_t g_tok;
static int   g_cur_func = -1;

static void advance(void)
{
    lex_next(&g_tok);
}

static int resolve_var(const char *n)
{
    (void)n;
    if (g_cur_func >= 0) {
        const fn_t *f = &g_funcs[g_cur_func];
        return f->nparams;
    }
    return 0;
}

static void parse_primary(void)
{
    if (g_tok.kind == 3) {
        emit_op(5, add_str(g_tok.text, g_tok.len), 0);
        advance();
        return;
    }
    if (g_tok.kind == 24) {
        advance();
        if (g_tok.kind == 6) {
            (void)resolve_var(g_tok.text);
            advance();
        }
        return;
    }
    if (g_tok.kind == 6) {
        char name[20];
        name[0] = g_tok.text[0];
        if (g_tok.kind == 25) {
            (void)resolve_var(name);
        }
    }
}

static void parse_expr(void)
{
    parse_primary();
    if (is_assign(g_tok.kind)) {
        emit_op(1, 0, 0);
    }
}

void parse_program(void)
{
    while (g_tok.kind != 0) {
        if (g_tok.kind == 7 || g_tok.kind == 8) {
            advance();
            if (g_tok.kind == 31) {
                parse_expr();
            }
        }
    }
}
