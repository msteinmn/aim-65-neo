# Calypsi 5.19 (`cc65816`) Bug Report: Internal Compiler Error in `Translator/Compiler/EBK/Support.hs:67`

## Bug 7: Internal Compiler Error (`Translator/Compiler/EBK/Support.hs:67`) at `-O1`/`-O2` When Inlining Small `static` Helper Across Call Chain

### Summary
In Calypsi `cc65816` 5.19, compiling valid ISO C99 code with `-O1` or `-O2` crashes with an internal compiler error (unhandled empty list pattern match in the optimizer/EBK pass):

```text
internal error: Translator/Compiler/EBK/Support.hs:67:9-34: Irrefutable pattern failed for pattern hd : _
```

The crash occurs in both `--code-model=large` and `--code-model=small` (with or without `--no-cross-call`) when a small `static` wrapper function (`advance()`) that calls an `extern` function with the address of a `static` struct (`&g_tok`) is called across multiple branches of a `static` call chain (`parse_program` -> `parse_expr` -> `parse_primary` -> `resolve_var`/`advance`). Compiling at `-O0` succeeds, and replacing `static void advance(void)` with a macro avoids the crash at `-O1`.

### Environment
* **Compiler:** Calypsi ISO C compiler for 65816 version 5.19 (`cc65816 --version`)
* **Target:** W65C816S (`--core=65816`)
* **Reproduces with:**
  * `--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`
  * `--core=65816 --code-model=large --data-model=large -O1`
  * `--core=65816 --code-model=large --data-model=large -O2 --no-cross-call`
  * `--core=65816 --code-model=small --data-model=small -O1`
* **Does NOT reproduce with:**
  * `--core=65816 --code-model=large --data-model=large -O0 --no-cross-call`
  * Host `cc -std=c99 -Wall -Wextra -Werror -pedantic -c` (0 warnings, 0 errors)

### Minimal Reproducer (`bug7_ebk_ice.c`)
```c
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
```

### Command & Observed Output
```bash
cc65816 --core=65816 --code-model=large --data-model=large -O1 -c bug7_ebk_ice.c -o bug7_ebk_ice.o
```
Output:
```text
internal error: Translator/Compiler/EBK/Support.hs:67:9-34: Irrefutable pattern failed for pattern hd : _
```

### Expected Behavior
`cc65816` compiles `bug7_ebk_ice.c` cleanly into an object file at `-O1` and `-O2`, matching `-O0`.

### Workaround
Replace the 1-line `static` wrapper function with a preprocessor macro so the optimizer does not inline/transform `advance()` across the call graph:
```c
#define advance() lex_next(&g_tok)
```
Applied in `fuzix/userland/awk/awk_parse.c` (`#define advance() awk_lex_next(&g_tok)`).
