#ifndef AIM65_FUZIX_AWK_H
#define AIM65_FUZIX_AWK_H

#include <stddef.h>
#include <stdint.h>

#ifdef AWK_HOST_BUILD
#include <math.h>
#include <regex.h>
typedef double awk_num_t;
#define AWK_ADD(a,b)    ((a) + (b))
#define AWK_SUB(a,b)    ((a) - (b))
#define AWK_MUL(a,b)    ((a) * (b))
#define AWK_DIV(a,b)    ((a) / (b))
#define AWK_NEG(a)      (-(a))
#define AWK_CMP(a,b)    (((a) < (b)) ? -1 : (((a) > (b)) ? 1 : 0))
#define AWK_I32_TO_N(i) ((double)(i))
#define AWK_N_TO_I32(x) ((int32_t)(x))
#define AWK_SQRT(x)     sqrt(x)
#define AWK_SIN(x)      sin(x)
#define AWK_COS(x)      cos(x)
#define AWK_ATAN2(y,x)  atan2((y), (x))
#define AWK_EXP(x)      exp(x)
#define AWK_LOG(x)      log(x)
#define AWK_POW(a,b)    pow((a), (b))
#define AWK_FMOD(a,b)   fmod((a), (b))
#define AWK_FABS(x)     fabs(x)
#define AWK_TRUNC(x)    trunc(x)
#define AWK_ISNAN(x)    isnan(x)
#define AWK_ISINF(x)    isinf(x)
#else
#include <math.h>
#include <neo_math.h>
#include <regexp.h>
typedef float awk_num_t;
#define AWK_ADD(a,b)    neo_faddf((a), (b))
#define AWK_SUB(a,b)    neo_fsubf((a), (b))
#define AWK_MUL(a,b)    neo_fmulf((a), (b))
#define AWK_DIV(a,b)    neo_fdivf((a), (b))
#define AWK_NEG(a)      neo_fsubf(0.0f, (a))
#define AWK_CMP(a,b)    neo_fcmpf((a), (b))
#define AWK_I32_TO_N(i) neo_i32_to_f32(i)
#define AWK_N_TO_I32(x) neo_f32_to_i32(x)
#define AWK_SQRT(x)     neo_sqrtf(x)
#define AWK_SIN(x)      neo_sinf(x)
#define AWK_COS(x)      neo_cosf(x)
#define AWK_ATAN2(y,x)  neo_atan2f((y), (x))
#define AWK_EXP(x)      neo_expf(x)
#define AWK_LOG(x)      neo_logf(x)
#define AWK_POW(a,b)    powf((a), (b))
#define AWK_FMOD(a,b)   fmodf((a), (b))
#define AWK_FABS(x)     fabsf(x)
#define AWK_TRUNC(x)    truncf(x)
#define AWK_ISNAN(x)    __neo_isnanf(x)
#define AWK_ISINF(x)    __neo_isinff(x)
#endif

/* Tuned limits for single-bank 64 KiB 0x80A8 FUZIX binary */
#define AWK_MAX_CODE       768
#define AWK_MAX_CONSTS      96
#define AWK_MAX_SYMS        64
#define AWK_MAX_FUNCS       12
#define AWK_MAX_PARAMS       6
#define AWK_MAX_RULES       24
#define AWK_MAX_FIELDS      48
#define AWK_MAX_STACK       48
#define AWK_MAX_FRAMES       8
#define AWK_MAX_LOOPS        8
#define AWK_MAX_ITERS        6
#define AWK_MAX_OUTFILES     6
#define AWK_MAX_LINE       512
#define AWK_MAX_NAME        20
#define AWK_MAX_TOK_STR    256

/* Value flags */
#define VAL_NUM      0x01
#define VAL_STR      0x02
#define VAL_NUMSTR   0x04  /* string came from input field/var; numeric if looks numeric */
#define VAL_UNINIT   0x08

typedef struct {
    unsigned char flags;
    awk_num_t     num;
    char         *str;
    size_t        len;
} awk_val_t;

/* Compiled regex wrapper (FUZIX Henry Spencer regexp or host POSIX regex_t) */
typedef struct {
    char *pat;
#ifdef AWK_HOST_BUILD
    regex_t re;
    int     ok;
#else
    regexp *re;
#endif
} awk_re_t;

/* Associative array bucket */
typedef struct awk_hent {
    char            *key;
    awk_val_t        val;
    struct awk_hent *next;
} awk_hent_t;

typedef struct {
    awk_hent_t **buckets;
    size_t       nbuckets;
    size_t       count;
} awk_arr_t;

/* Symbol entry (global scalar, array, or builtin) */
enum {
    SYM_VAR = 0,
    SYM_ARR = 1
};

/* Well-known builtin symbol indices */
enum {
    BI_FS = 0,
    BI_OFS,
    BI_RS,
    BI_ORS,
    BI_OFMT,
    BI_CONVFMT,
    BI_SUBSEP,
    BI_NR,
    BI_FNR,
    BI_NF,
    BI_FILENAME,
    BI_RSTART,
    BI_RLENGTH,
    BI_ARGC,
    BI_ARGV,
    BI_COUNT
};

typedef struct {
    char      name[AWK_MAX_NAME];
    int       is_arr;
    awk_val_t val;
    awk_arr_t arr;
} awk_sym_t;

/* User-defined function metadata */
typedef struct {
    char name[AWK_MAX_NAME];
    int  addr;
    int  nparams;
    char params[AWK_MAX_PARAMS][AWK_MAX_NAME];
} awk_func_t;

/* Pattern-action rule */
enum {
    RULE_BEGIN = 0,
    RULE_END,
    RULE_MAIN,
    RULE_RANGE
};

typedef struct {
    int kind;
    int pat1_addr;   /* -1 if unconditional */
    int pat2_addr;   /* for RULE_RANGE */
    int act_addr;    /* -1 => default { print $0 } */
    int in_range;
} awk_rule_t;

/* Bytecode instructions */
typedef enum {
    OP_NOP = 0,
    OP_HALT,
    OP_POP,
    OP_DUP,
    OP_PUSH_NUM,     /* a = const idx */
    OP_PUSH_STR,     /* a = const idx */
    OP_PUSH_UNINIT,
    OP_LOAD_SYM,     /* a = sym idx (global or local if negative: -(slot+1)) */
    OP_STORE_SYM,    /* a = sym idx, leaves value on stack */
    OP_LOAD_FIELD,   /* pops field index */
    OP_STORE_FIELD,  /* pops value, pops index, leaves value */
    OP_LOAD_ARR,     /* a = sym idx, pops key */
    OP_STORE_ARR,    /* a = sym idx, pops value, pops key, leaves value */
    OP_IN_ARR,       /* a = sym idx, pops key, pushes 0/1 */
    OP_DEL_ARR,      /* a = sym idx, pops key */
    OP_DEL_ALL,      /* a = sym idx */
    OP_ADD,
    OP_SUB,
    OP_MUL,
    OP_DIV,
    OP_MOD,
    OP_POW,
    OP_NEG,
    OP_POS,
    OP_NOT,
    OP_CONCAT,       /* pops b, a -> a..b */
    OP_JOIN_SUBSEP,  /* a = nargs (>=2), joins with SUBSEP */
    OP_EQ,
    OP_NE,
    OP_LT,
    OP_LE,
    OP_GT,
    OP_GE,
    OP_MATCH,        /* pops regex/pat, str -> 0/1 */
    OP_NMATCH,       /* pops regex/pat, str -> 0/1 */
    OP_JMP,          /* a = target pc */
    OP_JMP_FALSE,    /* pops cond, jumps if false */
    OP_JMP_TRUE,     /* pops cond, jumps if true */
    OP_AND_SHORT,    /* peeks cond; if false pops->pushes 0 and jumps a, else pops */
    OP_OR_SHORT,     /* peeks cond; if true pops->pushes 1 and jumps a, else pops */
    OP_PRINT,        /* a = nargs, b = redir (0=stdout, 1='>', 2='>>') */
    OP_PRINTF,       /* a = nargs, b = redir */
    OP_NEXT,
    OP_EXIT,         /* a = 1 if exit code on stack, else 0 */
    OP_BUILTIN,      /* a = builtin id, b = nargs */
    OP_SUB_GSUB,     /* a = (gsub?2:1), b = target kind (0=field0,1=sym,2=field,3=arr), c = sym idx */
    OP_CALL,         /* a = func idx, b = nargs */
    OP_RET,          /* returns top of stack */
    OP_FORIN_INIT,   /* a = arr sym idx, b = var sym idx, c = end pc */
    OP_FORIN_NEXT,   /* a = body pc, b = end pc */
    OP_FORIN_END,    /* pops iterator */
    OP_GETLINE,      /* a = target kind (0=$0, 1=sym), b = sym idx */
    OP_INC_SYM,      /* a = sym idx, b = (delta<0?-1:1) | (post?2:0) */
    OP_INC_FIELD,    /* pops field idx, b = flags */
    OP_INC_ARR       /* a = sym idx, pops key, b = flags */
} awk_op_t;

/* Built-in function IDs for OP_BUILTIN */
enum {
    FN_LENGTH = 1,
    FN_SUBSTR,
    FN_INDEX,
    FN_SPLIT,
    FN_MATCH,
    FN_TOLOWER,
    FN_TOUPPER,
    FN_SPRINTF,
    FN_INT,
    FN_SQRT,
    FN_SIN,
    FN_COS,
    FN_ATAN2,
    FN_EXP,
    FN_LOG,
    FN_RAND,
    FN_SRAND,
    FN_CLOSE,
    FN_SYSTEM
};

typedef struct {
    uint8_t op;
    int8_t  b;
    int16_t a;
} awk_ins_t;

typedef struct {
    int       is_num;
    awk_num_t num;
    char     *str;
    size_t    len;
} awk_const_t;

/* Tokens for lexer */
typedef enum {
    TOK_EOF = 0,
    TOK_NL,
    TOK_SEMI,
    TOK_NUM,
    TOK_STR,
    TOK_REGEX,
    TOK_IDENT,
    TOK_BEGIN,
    TOK_END,
    TOK_IF,
    TOK_ELSE,
    TOK_WHILE,
    TOK_DO,
    TOK_FOR,
    TOK_IN,
    TOK_BREAK,
    TOK_CONTINUE,
    TOK_NEXT,
    TOK_EXIT,
    TOK_DELETE,
    TOK_RETURN,
    TOK_FUNCTION,
    TOK_PRINT,
    TOK_PRINTF,
    TOK_GETLINE,
    TOK_LPAREN,
    TOK_RPAREN,
    TOK_LBRACE,
    TOK_RBRACE,
    TOK_LBRACK,
    TOK_RBRACK,
    TOK_COMMA,
    TOK_DOLLAR,
    TOK_QUEST,
    TOK_COLON,
    TOK_OR,
    TOK_AND,
    TOK_TILDE,
    TOK_NTILDE,
    TOK_EQ,
    TOK_NE,
    TOK_LT,
    TOK_LE,
    TOK_GT,
    TOK_GE,
    TOK_APPEND,      /* >> */
    TOK_ASSIGN,
    TOK_ADD_EQ,
    TOK_SUB_EQ,
    TOK_MUL_EQ,
    TOK_DIV_EQ,
    TOK_MOD_EQ,
    TOK_POW_EQ,
    TOK_PLUS,
    TOK_MINUS,
    TOK_STAR,
    TOK_SLASH,
    TOK_PERCENT,
    TOK_CARET,
    TOK_BANG,
    TOK_INC,
    TOK_DEC,
    TOK_PIPE
} awk_tok_t;

typedef struct {
    awk_tok_t kind;
    awk_num_t num;
    char      text[AWK_MAX_TOK_STR];
    size_t    len;
    int       line;
} awk_token_t;

/* Global state (static BSS across modules) */
extern awk_ins_t   g_code[AWK_MAX_CODE];
extern int         g_ncode;
extern awk_const_t g_consts[AWK_MAX_CONSTS];
extern int         g_nconsts;
extern awk_sym_t   g_syms[AWK_MAX_SYMS];
extern int         g_nsyms;
extern awk_func_t  g_funcs[AWK_MAX_FUNCS];
extern int         g_nfuncs;
extern awk_rule_t  g_rules[AWK_MAX_RULES];
extern int         g_nrules;
extern int         g_sandbox;
extern int         g_exiting;
extern int         g_exit_code;
extern char        g_rec_buf[AWK_MAX_LINE];

/* POSIX I/O & error helpers (zero stdio) */
void   awk_write_all(int fd, const char *buf, size_t len);
void   awk_puts_fd(int fd, const char *s);
void   awk_die(const char *msg);
void   awk_die2(const char *a, const char *b);
void  *awk_xmalloc(size_t n);
void  *awk_xrealloc(void *p, size_t n);
char  *awk_xstrndup(const char *s, size_t n);

/* awk_num.c */
int        awk_looks_numeric(const char *s, awk_num_t *out);
awk_num_t  awk_str_to_num(const char *s);
size_t     awk_fmt_num(awk_num_t v, const char *fmt, char *dst, size_t cap);
char      *awk_do_sprintf(const char *fmt, const awk_val_t *args, int nargs, size_t *out_len);

/* awk_lex.c */
void       awk_lex_init(const char *src);
void       awk_lex_next(awk_token_t *out);
void       awk_lex_rescan_regex(awk_token_t *tok);
int        awk_lex_line(void);

/* awk_parse.c */
void       awk_parse_program(const char *src);

/* awk_rt.c */
void       awk_rt_init(void);
void       awk_rt_cleanup(void);
awk_val_t  val_num(awk_num_t n);
awk_val_t  val_str(const char *s, size_t len);
awk_val_t  val_numstr(const char *s, size_t len);
awk_val_t  val_uninit(void);
awk_val_t  val_copy(const awk_val_t *v);
void       val_free(awk_val_t *v);
awk_num_t  val_to_num(const awk_val_t *v);
const char *val_to_str(awk_val_t *v, const char *fmt, char *tmp, size_t tmp_cap, size_t *len_out);
int        val_truthy(const awk_val_t *v);
int        val_compare(awk_val_t *a, awk_val_t *b);

int        sym_find_or_add(const char *name);
int        sym_find(const char *name);
int        func_find(const char *name);
awk_val_t *arr_get_ref(awk_arr_t *arr, const char *key, int create);
int        arr_has(const awk_arr_t *arr, const char *key);
void       arr_del(awk_arr_t *arr, const char *key);
void       arr_clear(awk_arr_t *arr);

void       awk_set_record(const char *line, size_t len);
awk_val_t  awk_get_field(int idx);
void       awk_set_field(int idx, awk_val_t v);
int        awk_re_match(const char *pat, const char *text, int *start_out, int *len_out);
int        awk_do_sub(const char *pat, const char *repl, const char *src, int is_gsub, char **out_str, size_t *out_len);
int        awk_do_split(const char *str, awk_arr_t *arr, const char *fs);

int        awk_out_open(const char *path, int append);
int        awk_out_close(const char *path);
void       awk_out_close_all(void);

/* awk_vm.c */
void       awk_vm_set_input(int fd, const char *filename);
int        awk_read_record(int fd, char *buf, size_t cap, size_t *len_out);
awk_val_t  awk_vm_run(int start_pc, int *did_next);
void       awk_run_begin(void);
void       awk_run_record(void);
void       awk_run_end(void);
void       awk_assign_var_arg(const char *arg);

#endif /* AIM65_FUZIX_AWK_H */
