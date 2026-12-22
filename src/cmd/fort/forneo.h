#ifndef FORNEO_H
#define FORNEO_H

#include <stdint.h>
#include <stdio.h>

/* =========================================================================
 * FOR-NEO v1 -> ANSI FORTRAN 77 Subset Compiler & Validator
 * Target: AIM-65 NEO 65C816 Native 16-bit (SD-DOS .PGZ) + Host Cross-Tool
 *
 * Memory Budget Notes (aim65-neo.scm):
 *   - Hardware C Stack (LoStack): $00:0300..$00:0FFF (3,328 bytes total).
 *     NEVER place large buffers on the stack; keep Lexer & scratch static.
 *   - CompilerState + Lexer live in static BSS (NearRAM/UserRAM ~24 KB),
 *     resetting per-unit tables after each PROGRAM / SUBROUTINE / FUNCTION.
 * ========================================================================= */

#define FN_LINE_BUF_SZ     512   /* Statement + up to 6 continuation lines */
#define FN_RAW_LINE_SZ     160   /* Single physical source line buffer     */
#define FN_TOK_SCRATCH_SZ  256   /* Static string literal token buffer     */
#define FN_STMT_TOKENS     128   /* Max tokens in one statement            */
#define FN_MAX_SYMS        256   /* Symbols per program unit               */
#define FN_MAX_LABELS      128   /* Numeric labels per unit                */
#define FN_MAX_FIXUPS      256   /* Forward branch/call patches (Phase 2)  */
#define FN_MAX_NODES       512
#define FN_MAX_STMTS       256   /* AST nodes per program unit             */
#define FN_STR_POOL_SZ    4096   /* Per-unit identifier & string pool      */
#define FN_MAX_GLOBALS      64   /* Cross-unit SUBROUTINE/FUNCTION/COMMON  */
#define FN_MAX_DIMS          3   /* ANSI F77 Subset max array dimensions   */
#define FN_MAX_PARAMS       16   /* Max dummy arguments per subprogram     */
#define FN_MAX_CTRL_DEPTH   16   /* Max nested DO / IF..THEN..ENDIF depth  */
#define FN_MAX_PATH        256   /* SD-DOS command line / path max length  */
#define FN_MAX_COMMONS      16   /* Blank + named COMMON blocks per program */
#define FN_MAX_DATA_INITS  256   /* Merged static DATA initializer spans    */
#define FN_MAX_UNIT_DATA   128   /* Pending DATA spans per program unit     */
#define FN_MAX_CHAR_INITS   64   /* Persistent CHARACTER DATA initializers  */
#define FN_CHAR_POOL_SZ    512   /* Persistent CHARACTER DATA string bytes  */
#define FN_MAX_FORMATS      32   /* FORMAT specifications per program unit  */
#ifdef FORT_HAS_ROM_SYMS_H
#include "rom_syms.h"
#endif
#ifndef FORT_SD_CMD_BUF
#define FORT_SD_CMD_BUF    0x1F71FAUL
#endif
#ifndef FORT_SD_ACTIVE_FD
#define FORT_SD_ACTIVE_FD  0x1F729FUL
#endif
#define FN_FMT_BUF_SZ      512   /* Compiled FORMAT bytecode per unit       */
#define FN_MAX_IO_SPECS     32   /* OPEN/CLOSE control-list specs per unit  */
#define FN_CHAR_MAX_LEN    255   /* Max CHARACTER*N length                  */

typedef enum {
    DIAG_NONE = 0,
    DIAG_SYNTAX,        /* Malformed Fortran syntax */
    DIAG_SEMA,          /* Type, dimension, order, arity, or label error */
    DIAG_UNSUPPORTED,   /* Valid F77/F90 construct outside current phase */
    DIAG_LIMIT,         /* Static compiler table capacity exceeded */
    DIAG_IO             /* File open/read/write failure */
} DiagKind;

typedef enum {
    TY_VOID = 0,
    TY_INT16,           /* INTEGER / INTEGER*2 (v1 default 16-bit signed) */
    TY_INT32,           /* INTEGER*4 (Phase 4) */
    TY_REAL32,          /* REAL / REAL*4 (Phase 4) */
    TY_LOGICAL16,       /* LOGICAL / LOGICAL*2 (0 = .FALSE., 1 = .TRUE.) */
    TY_CHAR             /* CHARACTER*N (Phase 4) */
} FnType;

typedef enum {
    SC_UNKNOWN = 0,     /* Implicitly typed or forward-declared symbol */
    SC_LOCAL,           /* Static local scalar or array in unit BSS */
    SC_DUMMY,           /* Pass-by-reference subroutine/function parameter */
    SC_RETVAL,          /* Function return variable (same name as FUNCTION) */
    SC_COMMON,          /* Member of a COMMON block (Phase 4) */
    SC_PARAM_CONST,     /* PARAMETER compile-time constant */
    SC_EXTERNAL,        /* External SUBROUTINE or FUNCTION */
    SC_INTRINSIC        /* Built-in F77 intrinsic function */
} StorageClass;

typedef enum {
    GLOB_MAIN = 1,
    GLOB_SUB,
    GLOB_FUNC,
    GLOB_BLOCKDATA,
    GLOB_COMMON
} GlobalKind;

typedef enum {
    FIX_LABEL_ABS16 = 1,
    FIX_LABEL_REL8,
    FIX_LABEL_REL16,
    FIX_GLOBAL_ABS24
} FixupKind;

typedef enum {
    TOK_EOF = 0,
    TOK_EOL,
    TOK_LABEL_DEF,      /* Leading statement label 1..99999 */
    TOK_IDENT,
    TOK_INT,
    TOK_REAL,
    TOK_STRING,
    /* Arithmetic & punctuation */
    TOK_PLUS,           /* + */
    TOK_MINUS,          /* - */
    TOK_STAR,           /* * */
    TOK_SLASH,          /* / */
    TOK_CONCAT,         /* // */
    TOK_POW,            /* ** */
    TOK_ASSIGN,         /* = */
    TOK_LPAREN,         /* ( */
    TOK_RPAREN,         /* ) */
    TOK_COMMA,          /* , */
    TOK_COLON,          /* : */
    /* F77 dotted relational & logical operators */
    TOK_EQ,             /* .EQ. */
    TOK_NE,             /* .NE. */
    TOK_LT,             /* .LT. */
    TOK_LE,             /* .LE. */
    TOK_GT,             /* .GT. */
    TOK_GE,             /* .GE. */
    TOK_AND,            /* .AND. */
    TOK_OR,             /* .OR. */
    TOK_NOT,            /* .NOT. */
    TOK_EQV,            /* .EQV. */
    TOK_NEQV,           /* .NEQV. */
    TOK_TRUE,           /* .TRUE. */
    TOK_FALSE,          /* .FALSE. */
    /* Keywords */
    KW_PROGRAM,
    KW_BLOCK,
    KW_SUBROUTINE,
    KW_FUNCTION,
    KW_END,
    KW_INTEGER,
    KW_REAL,
    KW_LOGICAL,
    KW_CHARACTER,
    KW_DOUBLE,
    KW_PRECISION,
    KW_COMPLEX,
    KW_DIMENSION,
    KW_PARAMETER,
    KW_COMMON,
    KW_EQUIVALENCE,
    KW_DATA,
    KW_SAVE,
    KW_IMPLICIT,
    KW_EXTERNAL,
    KW_INTRINSIC,
    KW_GOTO,
    KW_IF,
    KW_THEN,
    KW_ELSEIF,
    KW_ELSE,
    KW_ENDIF,
    KW_DO,
    KW_ENDDO,
    KW_CALL,
    KW_PRINT,
    KW_READ,
    KW_WRITE,
    KW_OPEN,
    KW_CLOSE,
    KW_REWIND,
    KW_BACKSPACE,
    KW_ENDFILE,
    KW_INQUIRE,
    KW_FORMAT,
    KW_RETURN,
    KW_STOP,
    KW_CONTINUE
} TokenKind;

typedef struct {
    TokenKind kind;
    uint16_t  line;
    int32_t   ival;
    uint16_t  str_off;
} Token;

typedef struct {
    int16_t lo;
    int16_t hi;
} DimBound;

typedef struct {
    uint16_t     name_off;
    FnType       type;
    StorageClass sclass;
    uint16_t     elem_size;
    uint16_t     char_len;      /* 1..255 for CHARACTER*N, 0 for CHARACTER*(*) */
    uint16_t     const_str_off; /* Pool offset for CHARACTER PARAMETER          */
    uint8_t      param_slot;    /* 0-based dummy parameter index (SC_DUMMY)     */
    uint8_t      ndim;
    DimBound     dims[FN_MAX_DIMS];
    int32_t      const_val;
    uint16_t     addr_or_off;   /* Static byte offset, dummy slot, or intrinsic ID */
    uint8_t      explicit_type;
    uint8_t      explicit_intrinsic;
    uint8_t      used;
    int8_t       common_idx;    /* -1 if not SC_COMMON, else index in cs->commons */
    uint8_t      common_order;  /* Declaration sequence within COMMON in this unit */
} Symbol;

typedef struct {
    uint32_t label_num;
    uint16_t code_off;
    uint16_t def_line;
    uint16_t ref_line;
    uint8_t  defined;
    uint8_t  referenced;
    uint8_t  is_exec_target;
    uint8_t  is_format;
} LabelEntry;

typedef struct {
    uint16_t  patch_off;
    uint16_t  target_idx;
    FixupKind fixup_kind;
} Fixup;

typedef enum {
    CTRL_DO = 1,
    CTRL_IF
} CtrlKind;

typedef struct {
    CtrlKind kind;
    uint32_t target_label;
    int16_t  var_sym;
    uint16_t open_line;
    uint8_t  seen_else;
} CtrlFrame;

typedef enum {
    INTR_IABS = 1,
    INTR_MOD,
    INTR_MIN0,
    INTR_MAX0,
    INTR_ISIGN,
    INTR_IDIM,
    INTR_INT,
    INTR_LEN,
    INTR_INDEX,
    INTR_CHAR,
    INTR_ICHAR,
    INTR_REAL,
    INTR_FLOAT,
    INTR_IFIX,
    INTR_ABS,
    INTR_AMOD,
    INTR_SQRT,
    INTR_SIN,
    INTR_COS,
    INTR_TAN,
    INTR_EXP,
    INTR_LOG,
    INTR_LOG10,
    INTR_ATAN,
    INTR_ATAN2,
    INTR_NINT,
    INTR_SIGN,
    INTR_DIM,
    INTR_MIN,
    INTR_MAX,
    INTR_AMIN1,
    INTR_AMAX1
} IntrinsicId;

typedef enum {
    ND_INT = 1,
    ND_BOOL,
    ND_STR,
    ND_VAR,
    ND_ARRAY_REF,
    ND_SUBSTR,
    ND_CALL_EXPR,
    ND_BINOP,
    ND_UNOP,
    ND_ASSIGN,
    ND_GOTO,
    ND_IF_LOGICAL,
    ND_IF_BLOCK,
    ND_ELSEIF,
    ND_ELSE,
    ND_ENDIF,
    ND_DO,
    ND_CALL_STMT,
    ND_PRINT,
    ND_READ,
    ND_OPEN,
    ND_CLOSE,
    ND_REWIND,
    ND_BACKSPACE,
    ND_ENDFILE,
    ND_INQUIRE,
    ND_REAL,
    ND_RETURN,
    ND_STOP,
    ND_CONTINUE
} NodeKind;

typedef struct {
    NodeKind kind;
    FnType   type;
    int16_t  op;
    int16_t  a;
    int16_t  b;
    int16_t  c;         /* Also next-sibling link for argument/subscript/I/O lists */
    int32_t  ival;
    uint16_t line;
} AstNode;

typedef struct {
    char       name[8];
    GlobalKind kind;
    FnType     ret_type;
    uint8_t    arity;
    uint8_t    has_arity;       /* 1 once defined OR first called */
    uint8_t    defined;
    uint16_t   first_ref_line;
    uint16_t   size_bytes;
    uint16_t   param_base;
    uint16_t   char_len_base;   /* Parallel 16-bit char length slots for dummy args */
    uint16_t   ret_char_len;    /* Return length if ret_type == TY_CHAR             */
    uint32_t   resolved_addr;
} GlobalSym;

typedef struct {
    char     name[8];        /* "" for blank COMMON, else 1..6 uppercase chars */
    uint16_t max_size;       /* Max byte length across all program units       */
    uint16_t unit_cursor;    /* Per-unit byte cursor (computed in sema)        */
    uint16_t base_addr;      /* Final Bank $02 address assigned in finalize    */
    uint16_t first_line;
    uint8_t  has_data;       /* 1 if initialized via DATA                      */
} CommonBlock;

typedef struct {
    int16_t  target_id;      /* >= 0: fixed Bank $02 addr (unit) or sym_idx; < 0: -(common_idx + 1) */
    uint16_t byte_off;       /* Byte offset from symbol/COMMON base (or Bank $02 addr when resolved) */
    uint16_t count;          /* Number of consecutive 16-bit words             */
    uint16_t val;            /* 16-bit two's complement / logical pattern      */
} DataInit;

typedef struct {
    int16_t  sym_idx;
    uint16_t elem_idx;       /* 0-based flat column-major element index        */
    uint16_t count;          /* Consecutive elements with same constant value  */
    uint16_t val;
    uint32_t val32;          /* 32-bit payload for TY_INT32 / TY_REAL32        */
    uint16_t str_off;        /* Unit str_pool offset when val_type == TY_CHAR  */
    FnType   val_type;
    uint16_t line;
} UnitDataItem;

typedef enum {
    FMT_OP_END       = 0x00,
    FMT_OP_I         = 0x01, /* [op, w, m] : Iw (m=255 -> default 1) or Iw.m */
    FMT_OP_A         = 0x02, /* [op, w]    : A (w=0 -> var len) or Aw        */
    FMT_OP_X         = 0x03, /* [op, n]    : nX                              */
    FMT_OP_SLASH     = 0x04, /* [op]       : /                               */
    FMT_OP_LIT       = 0x05, /* [op, len, chars...]                          */
    FMT_OP_GRP_START = 0x06, /* [op, rep, skip_lo, skip_hi]                  */
    FMT_OP_GRP_END   = 0x07, /* [op]                                         */
    FMT_OP_F         = 0x08, /* [op, w, d] : Fw.d                            */
    FMT_OP_E         = 0x09, /* [op, w, d] : Ew.d                            */
    FMT_OP_L         = 0x0A, /* [op, w]    : Lw                              */
    FMT_OP_T         = 0x0B, /* [op, n]    : Tn (1-based column)             */
    FMT_OP_TL        = 0x0C, /* [op, n]    : TLn (tab left n columns)        */
    FMT_OP_TR        = 0x0D  /* [op, n]    : TRn (tab right n columns)       */
} FmtOp;

typedef struct {
    int16_t  target_id;      /* 0: fixed Bank $02 addr in byte_off; < 0: -(common_idx + 1) */
    uint16_t byte_off;
    uint16_t elem_len;       /* Target CHARACTER*N byte length                  */
    uint16_t repeat_count;   /* Consecutive elements initialized to this string */
    uint16_t cpool_off;      /* Offset in cs->char_init_pool                    */
    uint16_t src_len;        /* Source string length in char_init_pool           */
} CharDataInit;

typedef struct {
    uint32_t label_num;
    uint16_t bc_off;
    uint16_t bc_len;
    uint16_t revert_off;     /* Bytecode offset for ANSI F77 format reversion   */
    uint16_t line;
} FormatEntry;

#define IO_KIND_OPEN      0u
#define IO_KIND_CLOSE     1u
#define IO_KIND_READ      2u
#define IO_KIND_WRITE     3u
#define IO_KIND_REWIND    4u
#define IO_KIND_BACKSPACE 5u
#define IO_KIND_ENDFILE   6u
#define IO_KIND_INQUIRE   7u
#define IO_OP_SPEC_BIT    0x40 /* Set in ND_PRINT/ND_READ nd->op when nd->b indexes io_specs[] */

typedef struct {
    int16_t  unit_expr;     /* INTEGER unit expression (-1 = console '*')  */
    int16_t  file_expr;     /* Optional CHARACTER FILE= (-1 if omitted)    */
    int16_t  status_expr;   /* Optional CHARACTER STATUS= (-1 if omitted)  */
    int16_t  access_expr;   /* Optional CHARACTER ACCESS= (-1 if omitted)  */
    int16_t  form_expr;     /* Optional CHARACTER FORM= (-1 if omitted)    */
    int16_t  blank_expr;    /* Optional CHARACTER BLANK= (-1 if omitted)   */
    int16_t  iostat_expr;   /* Optional INTEGER IOSTAT= lvalue (-1)        */
    int16_t  exist_expr;    /* Optional LOGICAL EXIST= lvalue (-1)         */
    int16_t  opened_expr;   /* Optional LOGICAL OPENED= lvalue (-1)        */
    int16_t  named_expr;    /* Optional LOGICAL NAMED= lvalue (-1)         */
    int16_t  number_expr;   /* Optional INTEGER NUMBER= lvalue (-1)        */
    int16_t  name_expr;     /* Optional CHARACTER NAME= lvalue (-1)        */
    int16_t  fmt_b;         /* Compiled format index (for READ/WRITE)      */
    int32_t  fmt_ival;      /* Unresolved FORMAT label (when fmt_op == 1)  */
    uint32_t err_label;     /* Optional ERR= statement label (0 if none)   */
    uint32_t end_label;     /* Optional END= statement label (READ only)   */
    uint8_t  fmt_op;        /* 0 = '*', 1 = label, 2 = compiled format     */
    uint8_t  io_kind;       /* IO_KIND_*                                   */
} IoSpec;


typedef struct {
    int16_t  node;
    uint32_t label;
} StmtEntry;

typedef struct {
    FILE      *fp;
    const char *filename;
    uint16_t   phys_line;
    uint16_t   stmt_start_line;
    uint8_t    eof_reached;
    uint8_t    has_pushback;
    uint16_t   pushback_num;
    char       pushback_line[FN_RAW_LINE_SZ];
    char       raw_cur[FN_RAW_LINE_SZ];
    char       raw_next[FN_RAW_LINE_SZ];
    char       tok_scratch[FN_TOK_SCRATCH_SZ];
} Lexer;

typedef struct {
    /* Diagnostics */
    DiagKind   diag_kind;
    uint16_t   diag_line;
    char       diag_msg[128];

    /* Compiler mode flags */
    uint8_t    allow_real_v1;
    uint8_t    check_only;
    uint8_t    verbose;
    uint8_t    standalone;
#ifdef FORT_TARGET_FUZIX
    uint8_t    target_fuzix;
#endif

    /* Statement buffer & tokens */
    char       stmt_buf[FN_LINE_BUF_SZ];
    Token      toks[FN_STMT_TOKENS];
    uint16_t   tok_count;
    uint16_t   tok_pos;

    /* Per-unit arena tables (reset between units) */
    char       str_pool[FN_STR_POOL_SZ];
    uint16_t   str_pool_used;
    Symbol     syms[FN_MAX_SYMS];
    uint16_t   sym_count;
    LabelEntry labels[FN_MAX_LABELS];
    uint16_t   label_count;
    Fixup      fixups[FN_MAX_FIXUPS];
    uint16_t   fixup_count;
    AstNode    nodes[FN_MAX_NODES];
    uint16_t   node_count;
    CtrlFrame  ctrl_stack[FN_MAX_CTRL_DEPTH];
    uint8_t    ctrl_depth;

    /* Current unit state */
    uint8_t    in_unit;
    uint8_t    in_exec_part;
    GlobalKind unit_kind;
    char       unit_name[8];
    int16_t    unit_global_idx;
    uint16_t   unit_static_bytes;
    StmtEntry  stmts[FN_MAX_STMTS];
    uint16_t   stmt_count;
    uint16_t   unit_stmt_count;
    uint16_t   total_units;

    /* Per-unit COMMON member ordering & pending DATA items */
    uint8_t      unit_common_seq;
    UnitDataItem unit_data[FN_MAX_UNIT_DATA];
    uint16_t     unit_data_count;
    FormatEntry  formats[FN_MAX_FORMATS];
    IoSpec       io_specs[FN_MAX_IO_SPECS];
    uint16_t     io_spec_count;
    uint16_t     format_count;
    uint8_t      fmt_bc[FN_FMT_BUF_SZ];
    uint16_t     fmt_bc_used;

    /* Cross-unit persistent tables */
    GlobalSym    globals[FN_MAX_GLOBALS];
    uint16_t     global_count;
    CommonBlock  commons[FN_MAX_COMMONS];
    uint16_t     common_count;
    DataInit     data_inits[FN_MAX_DATA_INITS];
    uint16_t     data_init_count;
    CharDataInit char_inits[FN_MAX_CHAR_INITS];
    uint16_t     char_init_count;
    char         char_init_pool[FN_CHAR_POOL_SZ];
    uint16_t     char_init_pool_used;
} CompilerState;

/* Core state & diagnostics */
void        fn_init(CompilerState *cs);
void        fn_reset_unit(CompilerState *cs);
void        fn_error(CompilerState *cs, DiagKind kind, uint16_t line, const char *fmt, ...);
const char *fn_diag_name(DiagKind kind);
const char *fn_type_name(FnType t);
const char *fn_fmt_i32(int32_t v);

/* String pool */
uint16_t    fn_pool_add(CompilerState *cs, const char *s, uint16_t len);
const char *fn_pool_str(const CompilerState *cs, uint16_t off);

/* Hybrid Fixed/Free-Form Lexer */
void lex_init(Lexer *lx, FILE *fp, const char *filename);
int  lex_next_statement(CompilerState *cs, Lexer *lx);

/* Symbol & Global management */
FnType   sym_implicit_type(const CompilerState *cs, const char *name);
uint16_t sym_type_size(FnType t);
int16_t  sym_find(const CompilerState *cs, const char *name);
int16_t  sym_declare(CompilerState *cs, const char *name, FnType type,
                     StorageClass sc, uint8_t explicit_type, uint16_t line);
int16_t  sym_resolve_var(CompilerState *cs, const char *name, uint16_t line);
void     sym_register_intrinsics(CompilerState *cs);
int16_t  glob_find(const CompilerState *cs, const char *name);
int16_t  glob_get_or_add(CompilerState *cs, const char *name, GlobalKind kind, uint16_t line);
int16_t  common_find(const CompilerState *cs, const char *name);
int16_t  common_get_or_add(CompilerState *cs, const char *name, uint16_t line);
int      data_record_span(CompilerState *cs, int16_t target_id, uint16_t byte_off,
                          uint16_t count, uint16_t val, uint16_t line);
int      char_data_record(CompilerState *cs, int16_t target_id, uint16_t byte_off,
                          uint16_t elem_len, uint16_t repeat_count,
                          const char *src, uint16_t src_len, uint16_t line);
uint32_t fn_parse_real32_bits(const char *s, int neg);

/* Labels & AST */
int16_t  lbl_get_or_add(CompilerState *cs, uint32_t label_num);
int      lbl_define(CompilerState *cs, uint32_t label_num, uint16_t line);
int      lbl_reference(CompilerState *cs, uint32_t label_num, uint16_t line, uint8_t exec_target);
int16_t  ast_new(CompilerState *cs, NodeKind kind, FnType type, uint16_t line);

/* Parser & Semantic Analyzer */
int      parse_file(CompilerState *cs, Lexer *lx);
int      sema_validate_specs(CompilerState *cs, uint16_t line);
int      sema_finalize_unit(CompilerState *cs, uint16_t end_line);
int      sema_finalize_program(CompilerState *cs);

/* Phase 2: 65C816 Codegen & .PGZ Emitter */
void     cg_init(CompilerState *cs);
int      cg_emit_unit(CompilerState *cs);
int      cg_finalize_and_write(CompilerState *cs, const char *out_path);
int      pgz_write_file(CompilerState *cs, const char *path,
                        uint32_t load_addr, const uint8_t *code, uint32_t code_len,
                        uint32_t entry_addr);
#ifdef FORT_TARGET_FUZIX
int      fuzix_write_file(CompilerState *cs, const char *path,
                          const uint8_t *code, uint32_t code_len);
#endif

#endif /* FORNEO_H */
