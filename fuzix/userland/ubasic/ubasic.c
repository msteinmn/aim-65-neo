/*
 * Copyright (c) 2006, Adam Dunkels
 * All rights reserved.
 *
 * Copyright (c) 2015, Alan Cox
 * All rights reserved.
 *
 * Copyright (c) 2018, TK Chia
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions
 * are met:
 * 1. Redistributions of source code must retain the above copyright
 *    notice, this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 * 3. Neither the name of the author nor the names of its contributors
 *    may be used to endorse or promote products derived from this software
 *    without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE AUTHOR AND CONTRIBUTORS ``AS IS'' AND
 * ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED.  IN NO EVENT SHALL THE AUTHOR OR CONTRIBUTORS BE LIABLE
 * FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 * DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
 * OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
 * HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
 * LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
 * OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
 * SUCH DAMAGE.
 *
 */

#define DEBUG 0

#if DEBUG
#define DEBUG_PRINTF(...)  printf(__VA_ARGS__)
#else
#define DEBUG_PRINTF(...)
#endif

#include <stdio.h> /* printf() */
#include <stdlib.h> /* exit() */
#include <stdint.h> /* Types */
#include <string.h>
#include <time.h>
#include <ctype.h>
#include <unistd.h>

#include "ubasic.h"
#include <stdio.h>
#include <math.h>
#if !defined(__FUZIX__) && !defined(__CALYPSI__)
static const char *_uitoa(unsigned int v) {
    static char b[16];
    snprintf(b, sizeof(b), "%u", v);
    return b;
}
#endif
#include <errno.h>
#include "tokenizer.h"
#include "store.h"
#include "stream.h"

static char const *program_ptr;

#define MAX_GOSUB_STACK_DEPTH 10
static char const *gosub_stack[MAX_GOSUB_STACK_DEPTH];
static int gosub_stack_ptr;

struct for_state {
  char const *resume_token;	/* Token to resume execution at */
  var_t for_variable;
  value_t to;
  value_t step;
};

#define MAX_FOR_STACK_DEPTH 4
static struct for_state for_stack[MAX_FOR_STACK_DEPTH];
static int for_stack_ptr;

struct line_index {
  line_t line_number;
  char const *program_text_position;
  struct line_index *next;
};
struct line_index *line_index_head = NULL;
struct line_index *line_index_current = NULL;

#define MAX_VARNUM 26 * 11
#define MAX_SUBSCRIPT 2
#define MAX_STRING 26
#define MAX_ARRAY 26
static value_t variables[MAX_VARNUM];
static uint8_t *vararrays[MAX_ARRAY];	/* Could union with variables FIXME ?*/
static uint8_t variablesubs[MAX_ARRAY];
static uint16_t vardim[MAX_ARRAY][MAX_SUBSCRIPT];
static uint8_t *strings[MAX_STRING];
static uint8_t stringsubs[MAX_STRING];
static uint16_t stringdim[MAX_STRING][MAX_SUBSCRIPT];
static uint8_t nullstr[1] = { 0 };

static int ended;

static void expr(struct typevalue *val);
static void line_statements(void);
static void statements(void);
static uint8_t statementgroup(void);
static uint8_t statement(void);
static void index_free(void);

line_t line_num;
static const char *data_position;
static int data_seek;
static value_t last_rnd = 0.0f;

#define MAX_FN 26
#define MAX_FN_ARGS 3
struct fn_def {
  const char *body_pos;
  var_t params[MAX_FN_ARGS];
  uint8_t nargs;
};
static struct fn_def fn_table[MAX_FN];

static unsigned int array_base = 0;

#if defined(__linux__) || defined(__ia16__)

const char *_itoa(int v)
{
  static char buf[16];
  snprintf(buf, 16, "%d", v);
  return buf;
}

const char *_uitoa(int v)
{
  static char buf[16];
  snprintf(buf, 16, "%u", v);
  return buf;
}

#endif

/*---------------------------------------------------------------------------*/
static uint8_t expr_depth = 0;
static uint8_t vars_inited = 0;
static const char *cont_pos = NULL;
static line_t cont_line = 0;
static uint8_t cont_midline = 0;
static uint8_t can_cont = 0;
static int cur_out_ch = 0;

void ubasic_invalidate_cont(void)
{
  can_cont = 0;
  cont_pos = NULL;
}

void ubasic_clear_vars(void)
{
  int i;
  uint16_t k, total;

  if (!vars_inited) {
    stream_init();
    for (i = 0; i < MAX_STRING; i++)
      strings[i] = nullstr;
    vars_inited = 1;
  } else {
    stream_close_all();
    for (i = 0; i < MAX_STRING; i++) {
      if (stringsubs[i]) {
        uint8_t **ap = (uint8_t **)strings[i];
        total = (uint16_t)(stringdim[i][0] * stringdim[i][1]);
        if (ap) {
          for (k = 0; k < total; k++) {
            if (ap[k] && ap[k] != nullstr)
              free(ap[k]);
          }
          free(ap);
        }
        stringsubs[i] = 0;
        stringdim[i][0] = 0;
        stringdim[i][1] = 0;
      } else if (strings[i] && strings[i] != nullstr) {
        free(strings[i]);
      }
      strings[i] = nullstr;
    }
    for (i = 0; i < MAX_ARRAY; i++) {
      if (vararrays[i]) {
        free(vararrays[i]);
        vararrays[i] = NULL;
      }
      variablesubs[i] = 0;
      vardim[i][0] = 0;
      vardim[i][1] = 0;
    }
  }
  memset(variables, 0, sizeof(variables));
  memset(fn_table, 0, sizeof(fn_table));
  for_stack_ptr = 0;
  gosub_stack_ptr = 0;
  array_base = 0;
  expr_depth = 0;
  if (program_ptr) {
    data_position = program_ptr;
    data_seek = 1;
  }
  ubasic_invalidate_cont();
}

void ubasic_init(const char *program)
{
  program_ptr = program;
  index_free();
  ubasic_clear_vars();
  tokenizer_init(program);
  data_position = program_ptr;
  data_seek = 1;
  ended = 0;
  line_num = 0;
}

/*---------------------------------------------------------------------------*/
jmp_buf ubasic_err_jmp;
uint8_t ubasic_interactive = 0;
volatile sig_atomic_t ubasic_brk_flag = 0;

void ubasic_error(const char *err)
{
  const char *p;
  expr_depth = 0;
  cur_out_ch = 0;
  ubasic_invalidate_cont();
  ubasic_flush();
  write(2, "\n", 1);
  if (line_num) {
    p = _uitoa(line_num);
    write(2, p, strlen(p));
    write(2, ": ", 2);
  }
  write(2, err, strlen(err));
  write(2, " error.\n", 8);
  if (ubasic_interactive)
    longjmp(ubasic_err_jmp, 1);
  exit(1);
}
static const char syntax[] = { "Syntax" };
static const char badtype[] = { "Type mismatch" };
static const char divzero[] = { "Division by zero" };
static const char outofmemory[] = { "Out of memory" };
static const char badsubscript[] = { "Subscript" };
static const char redimension[] = { "Redimension" };
static const char badquant[] = { "Illegal quantity" };

static void syntax_error(void)
{
  ubasic_error(syntax);
}

/* Call back from the tokenizer on error */
void ubasic_tokenizer_error(void)
{
  syntax_error();
}

/*---------------------------------------------------------------------------*/
static uint8_t accept_tok(uint8_t token)
{
  if(token != current_token) {
    DEBUG_PRINTF("Token not what was expected (expected %d, got %d)\n",
                token, current_token);
    tokenizer_error_print();
    ubasic_error(syntax);
  }
  DEBUG_PRINTF("Expected %d, got it\n", token);
  tokenizer_next();
  /* This saves lots of extra calls - return the new token */
  return current_token;
}
/*---------------------------------------------------------------------------*/
static uint8_t accept_either(uint8_t tok1, uint8_t tok2)
{
  uint8_t t = current_token;
  if (t == tok2)
    accept_tok(tok2);
  else
    accept_tok(tok1);
  return t;
}
/*---------------------------------------------------------------------------*/
static int statement_end(void)
{
  uint8_t t = current_token;
  /* FIXME?? END OF FILE */
  if (t == TOKENIZER_NL || t == TOKENIZER_COLON || t == TOKENIZER_ELSE || t == TOKENIZER_ENDOFINPUT)
    return 1;
  return 0;
}

/*---------------------------------------------------------------------------*/
static void bracketed_expr(struct typevalue *v)
{
  accept_tok(TOKENIZER_LEFTPAREN);
  expr(v);
  accept_tok(TOKENIZER_RIGHTPAREN);
}
/*---------------------------------------------------------------------------*/
static void typecheck_int(struct typevalue *v)
{
  if (v->type != TYPE_INTEGER)
    ubasic_error(badtype);
}
/*---------------------------------------------------------------------------*/
static void typecheck_string(struct typevalue *v)
{
  if (v->type != TYPE_STRING)
    ubasic_error(badtype);
}
/*---------------------------------------------------------------------------*/
static void typecheck_same(struct typevalue *l, struct typevalue *r)
{
  if (l->type != r->type)
    ubasic_error(badtype);
}
/*---------------------------------------------------------------------------*/
static void range_check(struct typevalue *v, value_t top)
{
  typecheck_int(v);
  if (v->d.i > top || v->d.i < array_base)
    ubasic_error(badsubscript);
}
/*---------------------------------------------------------------------------*/
/* Temoporary implementation of string workspaces */

static uint8_t stringblob[512];
static uint8_t *nextstr;

static uint8_t *string_temp(int len)
{
  uint8_t *p = nextstr;
  if (len > 255)
    ubasic_error("String too long");
  nextstr += len + 1;
  if (nextstr > stringblob + sizeof(stringblob))
    ubasic_error("Out of temporary space");
  *p = len;
  return p;
}
/*---------------------------------------------------------------------------*/
static void string_temp_free(void)
{
  nextstr = stringblob;
}
/*---------------------------------------------------------------------------*/
static void string_cut(struct typevalue *o, struct typevalue *t, value_t l, value_t n)
{
  uint8_t *p = t->d.p;
  int f = *p;
  int li = (int)l;
  int ni = (int)n;

  if (li < 1)
    li = 1;
  if (li > f || ni <= 0)
    o->d.p = string_temp(0);
  else {
    f -= li - 1;
    if (f < ni)
      ni = f;
    o->d.p = string_temp(ni);
    memcpy(o->d.p + 1, p + li, ni);
  }
  o->type = TYPE_STRING;
}
/*---------------------------------------------------------------------------*/
static void string_cut_r(struct typevalue *o, struct typevalue *t, value_t r)
{
  int f = *t->d.p;
  int ri = (int)r;
  if (ri <= 0) {
    o->d.p = string_temp(0);
    o->type = TYPE_STRING;
  } else if (ri >= f)
    string_cut(o, t, 1, (value_t)f);
  else
    string_cut(o, t, (value_t)(f - ri + 1), (value_t)ri);
}
/*---------------------------------------------------------------------------*/
static value_t string_val(struct typevalue *t)
{
  static char vbuf[64];
  uint8_t *p = t->d.p;
  uint8_t l = *p++;
  if (l >= sizeof(vbuf))
    l = sizeof(vbuf) - 1;
  memcpy(vbuf, p, l);
  vbuf[l] = '\0';
  return (value_t)strtod(vbuf, NULL);
}
/*---------------------------------------------------------------------------*/
static value_t bracketed_intexpr(void)
{
  struct typevalue v;
  bracketed_expr(&v);
  typecheck_int(&v);
  return v.d.i;
}
/*---------------------------------------------------------------------------*/
static void funcexpr(struct typevalue *t, const char *f)
{
  accept_tok(TOKENIZER_LEFTPAREN);
  while(*f) {
    expr(t);
    if (*f != t->type)
      ubasic_error(badtype);
    if (*++f)
      accept_tok(TOKENIZER_COMMA);
    t++;
  }
  accept_tok(TOKENIZER_RIGHTPAREN);
}
/*---------------------------------------------------------------------------*/
static int parse_subscripts(struct typevalue *v)
{
    accept_tok(TOKENIZER_LEFTPAREN);
    expr(v);
    if (accept_either(TOKENIZER_COMMA, TOKENIZER_RIGHTPAREN) == TOKENIZER_COMMA) {
      expr(++v);
      accept_tok(TOKENIZER_RIGHTPAREN);
      return 2;
    }
    return 1;
}

/*---------------------------------------------------------------------------*/
static void varfactor(struct typevalue *v)
{
  var_t var = tokenizer_variable_num();
  struct typevalue s[MAX_SUBSCRIPT];
  int n = 0;
  /* Sinclair style A$(2 TO 5) would also need to be parsed here if added */
  accept_either(TOKENIZER_INTVAR, TOKENIZER_STRINGVAR);
  if (current_token == TOKENIZER_LEFTPAREN)
    n = parse_subscripts(s);
  ubasic_get_variable(var, v, n, s);
  DEBUG_PRINTF("varfactor: obtaining %d from variable %d\n", v->d.i, tokenizer_variable_num());
}
/*---------------------------------------------------------------------------*/
static void factor(struct typevalue *v)
{
  uint8_t t = current_token;
  int len;
  struct typevalue arg[3];

  DEBUG_PRINTF("factor: token %d\n", current_token);
  switch(t) {
  case TOKENIZER_STRING:
    v->type = TYPE_STRING;
    len = tokenizer_string_len();
    v->d.p = string_temp(len);
    memcpy(v->d.p + 1, tokenizer_string(), len);
    DEBUG_PRINTF("factor: string %p\n", v->d.p);
    accept_tok(TOKENIZER_STRING);
    break;
  case TOKENIZER_NUMBER:
    v->d.i = tokenizer_num();
    v->type = TYPE_INTEGER;
    DEBUG_PRINTF("factor: number %d\n", v->d.i);
    accept_tok(TOKENIZER_NUMBER);
    break;
  case TOKENIZER_LEFTPAREN:
    accept_tok(TOKENIZER_LEFTPAREN);
    expr(v);
    accept_tok(TOKENIZER_RIGHTPAREN);
    break;
  case TOKENIZER_INTVAR:
  case TOKENIZER_STRINGVAR:
    varfactor(v);
    break;
  default:
    if (TOKENIZER_NUMEXP(t)) {
      accept_tok(t);
      switch(t) {
      case TOKENIZER_PEEK:
        funcexpr(arg,"I");
        v->d.i = peek_function(arg[0].d.i);
        break;
      case TOKENIZER_ABS:
        funcexpr(arg,"I");
        v->d.i = fabsf(arg[0].d.i);
        break;
      case TOKENIZER_INT:
        funcexpr(arg,"I");
        v->d.i = floorf(arg[0].d.i);
        break;
      case TOKENIZER_SGN:
        funcexpr(arg,"I");
        if (arg[0].d.i > 0.0f) v->d.i = 1.0f;
        else if (arg[0].d.i < 0.0f) v->d.i = -1.0f;
        else v->d.i = 0.0f;
        break;
      case TOKENIZER_LEN:
        funcexpr(arg,"S");
        v->d.i = *arg[0].d.p;
        break;
      case TOKENIZER_CODE:
        funcexpr(arg,"S");
        if (*arg[0].d.p)
          v->d.i = arg[0].d.p[1];
        else
          v->d.i = 0;
        break;
      case TOKENIZER_VAL:
        funcexpr(arg,"S");
        v->d.i = string_val(&arg[0]);
        break;
      case TOKENIZER_INSTR: {
        int start = 1;
        uint8_t *hp, *np;
        int hlen, nlen, i, found = 0;
        accept_tok(TOKENIZER_LEFTPAREN);
        expr(&arg[0]);
        accept_tok(TOKENIZER_COMMA);
        if (arg[0].type == TYPE_STRING) {
          expr(&arg[1]);
          if (arg[1].type != TYPE_STRING)
            ubasic_error(badtype);
          hp = arg[0].d.p;
          np = arg[1].d.p;
        } else {
          typecheck_int(&arg[0]);
          start = (int)arg[0].d.i;
          expr(&arg[1]);
          if (arg[1].type != TYPE_STRING)
            ubasic_error(badtype);
          accept_tok(TOKENIZER_COMMA);
          expr(&arg[2]);
          if (arg[2].type != TYPE_STRING)
            ubasic_error(badtype);
          hp = arg[1].d.p;
          np = arg[2].d.p;
        }
        accept_tok(TOKENIZER_RIGHTPAREN);
        hlen = *hp++;
        nlen = *np++;
        if (start < 1)
          start = 1;
        if (nlen == 0) {
          found = (start <= hlen) ? start : 0;
        } else if (start <= hlen && nlen <= hlen - (start - 1)) {
          for (i = start - 1; i <= hlen - nlen; i++) {
            if (memcmp(hp + i, np, (size_t)nlen) == 0) {
              found = i + 1;
              break;
            }
          }
        }
        v->d.i = (value_t)found;
        break;
      }
      case TOKENIZER_EOF: {
        int e;
        funcexpr(arg, "I");
        e = stream_eof((int)arg[0].d.i);
        if (e < 0)
          ubasic_error("Bad file number");
        v->d.i = e ? 1.0f : 0.0f;
        break;
      }
      case TOKENIZER_RND:
        if (current_token == TOKENIZER_LEFTPAREN) {
          funcexpr(arg, "I");
          if (arg[0].d.i < 0.0f)
            srand((unsigned int)(-arg[0].d.i));
          else if (arg[0].d.i == 0.0f) {
            v->d.i = last_rnd;
            break;
          }
        }
        last_rnd = (value_t)(rand() & 0x7fff) / 32768.0f;
        v->d.i = last_rnd;
        break;
      case TOKENIZER_SQR:
        funcexpr(arg, "I");
        if (arg[0].d.i < 0.0f)
          ubasic_error(badquant);
        v->d.i = sqrtf(arg[0].d.i);
        break;
      case TOKENIZER_PI:
        v->d.i = 3.14159265f;
        break;
      case TOKENIZER_SIN:
        funcexpr(arg, "I");
        v->d.i = sinf(arg[0].d.i);
        break;
      case TOKENIZER_COS:
        funcexpr(arg, "I");
        v->d.i = cosf(arg[0].d.i);
        break;
      case TOKENIZER_TAN:
        funcexpr(arg, "I");
        v->d.i = tanf(arg[0].d.i);
        break;
      case TOKENIZER_ATN:
        funcexpr(arg, "I");
        v->d.i = atanf(arg[0].d.i);
        break;
      case TOKENIZER_EXP:
        funcexpr(arg, "I");
        v->d.i = expf(arg[0].d.i);
        break;
      case TOKENIZER_LOG:
        funcexpr(arg, "I");
        if (arg[0].d.i <= 0.0f)
          ubasic_error(badquant);
        v->d.i = logf(arg[0].d.i);
        break;
      case TOKENIZER_FN: {
        int fn;
        uint8_t i, nargs;
        value_t fn_args[MAX_FN_ARGS], fn_saved[MAX_FN_ARGS];
        struct tok_state st;
        if (current_token != TOKENIZER_INTVAR)
          syntax_error();
        fn = tokenizer_variable_num();
        accept_tok(TOKENIZER_INTVAR);
        if (fn < 0 || fn >= MAX_FN || fn_table[fn].body_pos == NULL)
          ubasic_error("Undefined function");
        nargs = fn_table[fn].nargs;
        accept_tok(TOKENIZER_LEFTPAREN);
        for (i = 0; i < nargs; i++) {
          if (i > 0)
            accept_tok(TOKENIZER_COMMA);
          expr(&arg[0]);
          typecheck_int(&arg[0]);
          fn_args[i] = arg[0].d.i;
        }
        accept_tok(TOKENIZER_RIGHTPAREN);
        for (i = 0; i < nargs; i++) {
          fn_saved[i] = variables[fn_table[fn].params[i]];
          variables[fn_table[fn].params[i]] = fn_args[i];
        }
        tokenizer_save(&st);
        tokenizer_goto(fn_table[fn].body_pos);
        expr(&arg[0]);
        typecheck_int(&arg[0]);
        v->d.i = arg[0].d.i;
        tokenizer_restore(&st);
        for (i = 0; i < nargs; i++)
          variables[fn_table[fn].params[i]] = fn_saved[i];
        break;
      }
      default:
        syntax_error();
      }
      v->type = TYPE_INTEGER;
    }
    else if (TOKENIZER_STRINGEXP(t)) {
      accept_tok(t);
      switch(t) {
      case TOKENIZER_LEFTSTR:
        funcexpr(arg, "SI");
        string_cut(v, &arg[0], 1, arg[1].d.i);
        break;
      case TOKENIZER_RIGHTSTR:
        funcexpr(arg, "SI");
        string_cut_r(v, &arg[0], arg[1].d.i);
        break;
      case TOKENIZER_MIDSTR:
        funcexpr(arg, "SII");
        string_cut(v, &arg[0], arg[1].d.i, arg[2].d.i);
        break;
      case TOKENIZER_CHRSTR:
        funcexpr(arg, "I");
        v->d.p = string_temp(1);
        v->d.p[1] = (uint8_t)(int)arg[0].d.i;
        v->type = TYPE_STRING;
        break;
      case TOKENIZER_HEXSTR: {
        char hbuf[10], rev[10];
        uint32_t u;
        int pos = 0, rlen = 0, i;
        funcexpr(arg, "I");
        if (arg[0].d.i < 0.0f)
          u = (uint32_t)(int32_t)arg[0].d.i;
        else
          u = (uint32_t)arg[0].d.i;
        if (u == 0u) {
          hbuf[pos++] = '0';
        } else {
          while (u > 0u && rlen < 8) {
            uint8_t d = (uint8_t)(u & 0x0Fu);
            rev[rlen++] = (char)(d < 10u ? ('0' + d) : ('A' + d - 10u));
            u >>= 4;
          }
          for (i = rlen - 1; i >= 0; i--)
            hbuf[pos++] = rev[i];
        }
        v->d.p = string_temp(pos);
        memcpy(v->d.p + 1, hbuf, (size_t)pos);
        v->type = TYPE_STRING;
        break;
      }
      case TOKENIZER_STRSTR: {
        static char sbuf[32];
        int slen;
        funcexpr(arg, "I");
        slen = snprintf(sbuf, sizeof(sbuf), "%.6g", (double)arg[0].d.i);
        if (slen < 0)
          slen = 0;
        v->d.p = string_temp(slen);
        memcpy(v->d.p + 1, sbuf, slen);
        v->type = TYPE_STRING;
        break;
      }
      default:
        syntax_error();
      }
    }
    else
      syntax_error();
  }
}

/*---------------------------------------------------------------------------*/
static void unary(struct typevalue *v);

static void power(struct typevalue *v)
{
  struct typevalue e;
  factor(v);
  while (current_token == TOKENIZER_POWER) {
    tokenizer_next();
    unary(&e);
    typecheck_int(v);
    typecheck_int(&e);
    if (v->d.i == 0.0f && e.d.i < 0.0f)
      ubasic_error(divzero);
    if (v->d.i < 0.0f && floorf(e.d.i) != e.d.i)
      ubasic_error(badquant);
    v->d.i = powf(v->d.i, e.d.i);
  }
}

static void unary(struct typevalue *v)
{
  if (current_token == TOKENIZER_MINUS) {
    tokenizer_next();
    unary(v);
    typecheck_int(v);
    v->d.i = -v->d.i;
  } else if (current_token == TOKENIZER_PLUS) {
    tokenizer_next();
    unary(v);
    typecheck_int(v);
  } else {
    power(v);
  }
}

static void term(struct typevalue *v)
{
  struct typevalue f2;
  int op;

  unary(v);
  op = current_token;
  DEBUG_PRINTF("term: token %d\n", op);
  while(op == TOKENIZER_ASTR ||
       op == TOKENIZER_SLASH ||
       op == TOKENIZER_MOD) {
    tokenizer_next();
    unary(&f2);
    typecheck_int(v);
    typecheck_int(&f2);
    DEBUG_PRINTF("term: %d %d %d\n", v->d.i, op, f2.d.i);
    switch(op) {
    case TOKENIZER_ASTR:
      v->d.i *= f2.d.i;
      break;
    case TOKENIZER_SLASH:
      if (f2.d.i == 0)
        ubasic_error(divzero);
      v->d.i /= f2.d.i;
      break;
    case TOKENIZER_MOD:
      if (f2.d.i == 0.0f)
        ubasic_error(divzero);
      v->d.i = fmodf(v->d.i, f2.d.i);
      break;
    }
    op = current_token;
  }
  DEBUG_PRINTF("term: %d\n", v->d.i);
}
/*---------------------------------------------------------------------------*/
static void mathexpr(struct typevalue *v)
{
  struct typevalue t2;
  int op;

  term(v);
  op = current_token;
  DEBUG_PRINTF("mathexpr: token %d\n", op);
  while(op == TOKENIZER_PLUS ||
       op == TOKENIZER_MINUS ||
       op == TOKENIZER_BAND ||
       op == TOKENIZER_BOR) {
    tokenizer_next();
    term(&t2);
    if (op != TOKENIZER_PLUS)
      typecheck_int(v);
    typecheck_same(v, &t2);
    DEBUG_PRINTF("mathexpr: %d %d %d\n", v->d.i, op, t2.d.i);
    switch(op) {
    case TOKENIZER_PLUS:
      if (v->type == TYPE_INTEGER)
        v->d.i += t2.d.i;
      else {
        uint8_t *p;
        uint8_t l = *v->d.p;
        p = string_temp(l + *t2.d.p);
        memcpy(p + 1, v->d.p + 1, l);
        memcpy(p + l + 1, t2.d.p + 1, *t2.d.p);
        v->d.p = p;
      }
      break;
    case TOKENIZER_MINUS:
      v->d.i -= t2.d.i;
      break;
    case TOKENIZER_BAND:
      v->d.i = (value_t)((int16_t)v->d.i & (int16_t)t2.d.i);
      break;
    case TOKENIZER_BOR:
      v->d.i = (value_t)((int16_t)v->d.i | (int16_t)t2.d.i);
      break;
    }
    op = current_token;
  }
  DEBUG_PRINTF("mathexpr: %d\n", v->d.i);
}
/*---------------------------------------------------------------------------*/
static void relation(struct typevalue *r1)
{
  struct typevalue r2;
  int op;

  mathexpr(r1);
  op = current_token;
  DEBUG_PRINTF("relation: token %d\n", op);
  /* FIXME: unclear the while is correct here. It's not correct in most
     BASIC to write  A > B > C, rather relations should be two part linked
     with logic */
  while(op == TOKENIZER_LT ||
       op == TOKENIZER_GT ||
       op == TOKENIZER_EQ ||
       op == TOKENIZER_NE ||
       op == TOKENIZER_LE ||
       op == TOKENIZER_GE) {
    tokenizer_next();
    mathexpr(&r2);
    typecheck_same(r1, &r2);
    DEBUG_PRINTF("relation: %d %d %d\n", r1->d.i, op, r2.d.i);
    if (r1->type == TYPE_INTEGER) {
      switch(op) {
      case TOKENIZER_LT:
        r1->d.i = r1->d.i < r2.d.i;
        break;
      case TOKENIZER_GT:
        r1->d.i = r1->d.i > r2.d.i;
        break;
      case TOKENIZER_EQ:
        r1->d.i = r1->d.i == r2.d.i;
        break;
      case TOKENIZER_LE:
        r1->d.i = r1->d.i <= r2.d.i;
        break;
      case TOKENIZER_GE:
        r1->d.i = r1->d.i >= r2.d.i;
        break;
      case TOKENIZER_NE:
        r1->d.i = r1->d.i != r2.d.i;
        break;
      }
    } else {
      int n =*r1->d.p;
      if (*r2.d.p < n)
        n = *r2.d.p;
      n = memcmp(r1->d.p + 1, r2.d.p + 1, n);
      if (n == 0) {
        if (*r1->d.p > *r2.d.p)
          n = 1;
        else if (*r1->d.p < *r2.d.p)
          n = -1;
      }
      switch(op) {
        case TOKENIZER_LT:
          n = (n == -1);
          break;
        case TOKENIZER_GT:
          n = (n == 1);
          break;
        case TOKENIZER_EQ:
          n = (n == 0);
          break;
        case TOKENIZER_LE:
          n = (n != 1);
          break;
        case TOKENIZER_GE:
          n = (n != -1);
          break;
        case TOKENIZER_NE:
          n = (n != 0);
          break;
      }
      r1->d.i = n;
    }
    op = current_token;
    r1->type = TYPE_INTEGER;
  }
}
/*---------------------------------------------------------------------------*/
static void not_expr(struct typevalue *r)
{
  if (current_token == TOKENIZER_NOT) {
    tokenizer_next();
    not_expr(r);
    typecheck_int(r);
    r->d.i = (r->d.i == 0.0f) ? 1.0f : 0.0f;
  } else {
    relation(r);
  }
}

static void expr(struct typevalue *r1)
{
  struct typevalue r2;
  int op;

  if (++expr_depth > 10) {
    expr_depth = 0;
    ubasic_error("Expression too complex");
  }
  not_expr(r1);
  op = current_token;
  while(op == TOKENIZER_AND ||
        op == TOKENIZER_OR ||
        op == TOKENIZER_XOR) {
    tokenizer_next();
    not_expr(&r2);
    typecheck_int(r1);
    typecheck_int(&r2);
    switch(op) {
      case TOKENIZER_AND:
        r1->d.i = (r1->d.i != 0.0f && r2.d.i != 0.0f) ? 1.0f : 0.0f;
        break;
      case TOKENIZER_OR:
        r1->d.i = (r1->d.i != 0.0f || r2.d.i != 0.0f) ? 1.0f : 0.0f;
        break;
      case TOKENIZER_XOR:
        r1->d.i = ((r1->d.i != 0.0f) != (r2.d.i != 0.0f)) ? 1.0f : 0.0f;
        break;
    }
    op = current_token;
    r1->type = TYPE_INTEGER;
  }
  expr_depth--;
}
/*---------------------------------------------------------------------------*/
static value_t intexpr(void)
{
  struct typevalue t;
  expr(&t);
  typecheck_int(&t);
  return t.d.i;
}
/*---------------------------------------------------------------------------*/
static uint8_t *stringexpr(void)
{
  struct typevalue t;
  expr(&t);
  typecheck_string(&t);
  return t.d.p;
}
/*---------------------------------------------------------------------------*/
static void index_free(void) {
  if(line_index_head != NULL) {
    line_index_current = line_index_head;
    do {
      DEBUG_PRINTF("Freeing index for line %p.\n", (void *)line_index_current);
      line_index_head = line_index_current;
      line_index_current = line_index_current->next;
      free(line_index_head);
    } while (line_index_current != NULL);
    line_index_head = NULL;
  }
}
/*---------------------------------------------------------------------------*/
static char const *index_find(int linenum) {
  #if DEBUG
  int step = 0;
  #endif
  struct line_index *lidx;
  lidx = line_index_head;


  while(lidx != NULL && lidx->line_number != linenum) {
    lidx = lidx->next;

    #if DEBUG
    if(lidx != NULL) {
      DEBUG_PRINTF("index_find: Step %3d. Found index for line %d: %p.\n",
                   step, lidx->line_number,
                   lidx->program_text_position);
    }
    step++;
    #endif
  }
  if(lidx != NULL && lidx->line_number == linenum) {
    DEBUG_PRINTF("index_find: Returning index for line %d.\n", linenum);
    return lidx->program_text_position;
  }
  DEBUG_PRINTF("index_find: Returning NULL.\n");
  return NULL;
}
/*---------------------------------------------------------------------------*/
static void index_add(int linenum, char const* sourcepos) {
  struct line_index *new_lidx;

  if(line_index_head != NULL && index_find(linenum)) {
    return;
  }

  new_lidx = malloc(sizeof(struct line_index));
  new_lidx->line_number = linenum;
  new_lidx->program_text_position = sourcepos;
  new_lidx->next = NULL;

  if(line_index_head != NULL) {
    line_index_current->next = new_lidx;
    line_index_current = line_index_current->next;
  } else {
    line_index_current = new_lidx;
    line_index_head = line_index_current;
  }
  DEBUG_PRINTF("index_add: Adding index for line %d: %p.\n", linenum,
               sourcepos);
}
/*---------------------------------------------------------------------------*/
static void
jump_linenum_slow(int linenum)
{
  tokenizer_init(program_ptr);
  for (;;) {
    while (current_token == TOKENIZER_NL)
      tokenizer_next();
    if (current_token == TOKENIZER_ENDOFINPUT)
      ubasic_error("Undefined line");
    if (current_token != TOKENIZER_NUMBER)
      syntax_error();
    if ((int)tokenizer_num() == linenum)
      return;
    tokenizer_newline();
    if (current_token == TOKENIZER_NL)
      tokenizer_next();
  }
}
/*---------------------------------------------------------------------------*/
static int running_from_store(void)
{
  const char *st = store_text();
  size_t slen = store_text_len();
  return (slen > 0 && program_ptr == st);
}

static void
jump_linenum(int linenum)
{
  char const *pos;
  if (running_from_store()) {
    pos = store_find_line((line_t)linenum);
    if (pos == NULL)
      ubasic_error("Undefined line");
    tokenizer_goto(pos);
    return;
  }
  pos = index_find(linenum);
  if (pos != NULL) {
    tokenizer_goto(pos);
  } else {
    jump_linenum_slow(linenum);
  }
}
/*---------------------------------------------------------------------------*/
static void go_statement(void)
{
  int linenum;
  uint8_t t;

  t = accept_either(TOKENIZER_TO, TOKENIZER_SUB);
  if (t == TOKENIZER_TO) {
    linenum = intexpr();
    DEBUG_PRINTF("go_statement: go to %d.\n", linenum);
    if (!statement_end())
      syntax_error();
    DEBUG_PRINTF("go_statement: jumping.\n");
    jump_linenum(linenum);
    return;
  }
  linenum = intexpr();
  if (!statement_end())
    syntax_error();

  if(gosub_stack_ptr < MAX_GOSUB_STACK_DEPTH) {
    gosub_stack[gosub_stack_ptr] = tokenizer_pos();
    gosub_stack_ptr++;
    jump_linenum(linenum);
  } else {
    DEBUG_PRINTF("gosub_statement: gosub stack exhausted\n");
    ubasic_error("GOSUB stack overflow");
  }
}
/*---------------------------------------------------------------------------*/

static int chpos = 0;
static char outbuf[128];
static uint8_t outlen = 0;

void ubasic_flush(void)
{
  if (outlen) {
    write(1, outbuf, outlen);
    outlen = 0;
  }
}

static void charout(char c, void *unused)
{
  (void)unused;
  if (cur_out_ch > 0) {
    if (stream_putc(cur_out_ch, c) < 0) {
      cur_out_ch = 0;
      ubasic_error("I/O error");
    }
    return;
  }
  if (c == '\t') {
    do {
      charout(' ', NULL);
    } while (chpos % 8);
    return;
  }
  outbuf[outlen++] = c;
  if (outlen >= sizeof(outbuf) || c == '\n' || c == '\r')
    ubasic_flush();
  if ((c == 8 || c == 127) && chpos)
    chpos--;
  else if (c == '\r' || c == '\n')
    chpos = 0;
  else
    chpos++;
}

static void charreset(void)
{
  chpos = 0;
}

static void chartab(value_t v)
{
  if (v < 1)
    v = 1;
  if (chpos >= v)
    charout('\n', NULL);
  while(chpos < v - 1)
    charout(' ', NULL);
}

static void charoutstr(uint8_t *p)
{
  int len =*p++;
  while(len--)
    charout(*p++, NULL);
}

static void intout(value_t v)
{
  static char nbuf[32];
  const char *p = nbuf;
  snprintf(nbuf, sizeof(nbuf), "%.6g", (double)v);
  while (*p)
    charout(*p++, NULL);
}

static void print_statement(void)
{
  uint8_t nonl;
  uint8_t t;
  uint8_t nv = 0;
  int ch = 0;

  if (current_token == TOKENIZER_HASH) {
    accept_tok(TOKENIZER_HASH);
    ch = (int)intexpr();
    if (!stream_is_open(ch))
      ubasic_error("Bad file number");
    if (current_token == TOKENIZER_COMMA)
      accept_tok(TOKENIZER_COMMA);
    cur_out_ch = ch;
  }

  do {
    t = current_token;
    nonl = 0;
    DEBUG_PRINTF("Print loop\n");
    if (nv == 0) {
      if (t == TOKENIZER_STRING) {
        struct tok_state st;
        tokenizer_save(&st);
        tokenizer_next();
        if (current_token == TOKENIZER_COMMA ||
            current_token == TOKENIZER_SEMICOLON ||
            statement_end()) {
          tokenizer_restore(&st);
          tokenizer_string_func(charout, NULL);
          tokenizer_next();
          nv = 1;
          continue;
        }
        tokenizer_restore(&st);
      }
      if (TOKENIZER_STRINGEXP(t) ||
          TOKENIZER_NUMEXP(t) ||
          t == TOKENIZER_LEFTPAREN ||
          t == TOKENIZER_MINUS ||
          t == TOKENIZER_PLUS ||
          t == TOKENIZER_NOT) {
        struct typevalue pv;
        (void)stringexpr;
        expr(&pv);
        if (pv.type == TYPE_STRING)
          charoutstr(pv.d.p);
        else
          intout(pv.d.i);
        nv = 1;
        continue;
      } else if(t == TOKENIZER_TAB) {
        nv = 1;
        accept_tok(TOKENIZER_TAB);
        chartab(bracketed_intexpr());
        continue;
      } else if(t == TOKENIZER_AT) {
        int x,y;
        nv = 1;
        accept_tok(TOKENIZER_AT);
        y = intexpr();
        accept_tok(TOKENIZER_COMMA);
        x = intexpr();
        if (move_cursor(x,y))
          chpos = x;
        continue;
      }
    }
    nv = 0;
    if(t == TOKENIZER_COMMA) {
      charout('\t', NULL);
      nonl = 1;
      tokenizer_next();
    } else if(t == TOKENIZER_SEMICOLON) {
      nonl = 1;
      tokenizer_next();
    } else if (!statement_end()) {
      syntax_error();
      break;
    }
  } while(!statement_end());
  if (!nonl)
    charout('\n', 0);
  if (ch > 0) {
    cur_out_ch = 0;
    if (stream_flush(ch) < 0)
      ubasic_error("I/O error");
  }
  DEBUG_PRINTF("End of print\n");
}

/*---------------------------------------------------------------------------*/
static void if_statement(void)
{
  struct typevalue r;

  expr(&r);
  typecheck_int(&r);
  accept_tok(TOKENIZER_THEN);
  if (r.d.i != 0.0f) {
    if (current_token == TOKENIZER_NUMBER)
      jump_linenum((int)tokenizer_num());
    else
      statements();
  } else {
    int depth = 0;
    while (current_token != TOKENIZER_NL &&
           current_token != TOKENIZER_ENDOFINPUT) {
      if (current_token == TOKENIZER_REM) {
        tokenizer_newline();
        break;
      }
      if (current_token == TOKENIZER_IF) {
        depth++;
      } else if (current_token == TOKENIZER_ELSE) {
        if (depth == 0) {
          accept_tok(TOKENIZER_ELSE);
          if (current_token == TOKENIZER_NUMBER)
            jump_linenum((int)tokenizer_num());
          else
            statements();
          return;
        }
        depth--;
      }
      tokenizer_next();
    }
    if (current_token == TOKENIZER_NL)
      accept_tok(TOKENIZER_NL);
  }
}

/*---------------------------------------------------------------------------*/
static void let_statement(void)
{
  var_t var;
  struct typevalue v;
  struct typevalue s[MAX_SUBSCRIPT];
  int n = 0;

  var = tokenizer_variable_num();
  accept_either(TOKENIZER_INTVAR, TOKENIZER_STRINGVAR);
  if (current_token == TOKENIZER_LEFTPAREN)
    n = parse_subscripts(s);

  accept_tok(TOKENIZER_EQ);
  expr(&v);
  DEBUG_PRINTF("let_statement: assign %d to %d\n", var, v.d.i);
  ubasic_set_variable(var, &v, n, s);
}
/*---------------------------------------------------------------------------*/
static void return_statement(void)
{
  if(gosub_stack_ptr > 0) {
    gosub_stack_ptr--;
    tokenizer_goto(gosub_stack[gosub_stack_ptr]);
  } else {
    ubasic_error("Return without gosub");
  }
}
/*---------------------------------------------------------------------------*/
static void next_statement(void)
{
  int var = -1;
  struct for_state *fs;
  struct typevalue t;

  if (current_token == TOKENIZER_INTVAR) {
    var = tokenizer_variable_num();
    accept_tok(TOKENIZER_INTVAR);
  }

  while (for_stack_ptr > 0) {
    fs = &for_stack[for_stack_ptr - 1];
    if (var < 0 || var == fs->for_variable) {
      ubasic_get_variable(fs->for_variable, &t, 0, NULL);
      t.d.i += fs->step;
      ubasic_set_variable(fs->for_variable, &t, 0, NULL);
      if ((fs->step >= 0 && t.d.i <= fs->to) ||
          (fs->step < 0 && t.d.i >= fs->to))
        tokenizer_goto(fs->resume_token);
      else
        for_stack_ptr--;
      return;
    }
    for_stack_ptr--;
  }
  ubasic_error("Mismatched NEXT");
}
/*---------------------------------------------------------------------------*/
static void for_statement(void)
{
  var_t for_variable;
  value_t to, step = 1;
  struct typevalue t;

  for_variable = tokenizer_variable_num();
  accept_tok(TOKENIZER_INTVAR);
  accept_tok(TOKENIZER_EQ);
  expr(&t);
  typecheck_int(&t);
  /* The set also typechecks the variable */
  ubasic_set_variable(for_variable, &t, 0, NULL);
  accept_tok(TOKENIZER_TO);
  to = intexpr();
  if (current_token == TOKENIZER_STEP) {
    accept_tok(TOKENIZER_STEP);
    step = intexpr();
  }
  if (!statement_end())
    syntax_error();
  /* Save a pointer to the : or CR, when we return to statements it
     will do the right thing */
  if(for_stack_ptr < MAX_FOR_STACK_DEPTH) {
    struct for_state *fs = &for_stack[for_stack_ptr];
    fs->resume_token = tokenizer_pos();
    fs->for_variable = for_variable;
    fs->to = to;
    fs->step = step;
    DEBUG_PRINTF("for_statement: new for, var %d to %d step %d\n",
                fs->for_variable,
                fs->to,
                fs->step);

    for_stack_ptr++;
  } else {
    ubasic_error("FOR stack overflow");
  }
}
/*---------------------------------------------------------------------------*/
static void poke_statement(void)
{
  value_t poke_addr;
  value_t value;

  poke_addr = intexpr();
  accept_tok(TOKENIZER_COMMA);
  value = intexpr();

  poke_function(poke_addr, value);
}
/*---------------------------------------------------------------------------*/
static void end_statement(void)
{
  ubasic_invalidate_cont();
  ended = 1;
}

static void stop_statement(void)
{
  const char *p;
  ubasic_flush();
  write(2, "\nBREAK", 6);
  if (line_num) {
    write(2, " IN ", 4);
    p = _uitoa(line_num);
    write(2, p, strlen(p));
  }
  write(2, "\n", 1);

  if (line_num && running_from_store()) {
    if (current_token == TOKENIZER_COLON) {
      accept_tok(TOKENIZER_COLON);
      cont_pos = tokenizer_pos();
      cont_line = line_num;
      cont_midline = 1;
      can_cont = 1;
    } else {
      if (current_token == TOKENIZER_ELSE)
        tokenizer_newline();
      if (current_token == TOKENIZER_NL)
        accept_tok(TOKENIZER_NL);
      if (!tokenizer_finished()) {
        cont_pos = tokenizer_pos();
        cont_line = line_num;
        cont_midline = 0;
        can_cont = 1;
      } else {
        ubasic_invalidate_cont();
      }
    }
  } else {
    ubasic_invalidate_cont();
  }
  ended = 1;
}
/*---------------------------------------------------------------------------*/
static void rem_statement(void)
{
  tokenizer_newline();
}

/*---------------------------------------------------------------------------*/
static void data_statement(void)
{
  const char *p = tokenizer_pos();
  int in_quote = 0;
  while (*p && *p != '\n' && *p != '\r') {
    if (*p == '"')
      in_quote = !in_quote;
    else if (*p == ':' && !in_quote)
      break;
    p++;
  }
  if (in_quote)
    syntax_error();
  tokenizer_goto(p);
}

static void read_next_data_item(char *out, int maxlen, int *was_quoted)
{
  const char *p;
  int len = 0;

  if (data_seek) {
    struct tok_state st;
    tokenizer_save(&st);
    tokenizer_goto(data_position);
    while (1) {
      if (current_token == TOKENIZER_ENDOFINPUT) {
        tokenizer_restore(&st);
        ubasic_error("Out of data");
      }
      if (current_token == TOKENIZER_REM) {
        tokenizer_newline();
        tokenizer_next();
        continue;
      }
      if (current_token == TOKENIZER_DATA) {
        p = tokenizer_pos() + 4;
        break;
      }
      tokenizer_next();
    }
    tokenizer_restore(&st);
    data_seek = 0;
  } else {
    p = data_position;
  }

  while (*p == ' ' || *p == '\t')
    p++;

  *was_quoted = 0;
  if (*p == '"') {
    *was_quoted = 1;
    p++;
    while (*p && *p != '"' && *p != '\n' && *p != '\r') {
      if (len < maxlen - 1)
        out[len++] = *p;
      p++;
    }
    if (*p != '"')
      syntax_error();
    p++;
    while (*p == ' ' || *p == '\t')
      p++;
  } else {
    while (*p && *p != ',' && *p != ':' && *p != '\n' && *p != '\r') {
      if (len < maxlen - 1)
        out[len++] = *p;
      p++;
    }
    while (len > 0 && (out[len - 1] == ' ' || out[len - 1] == '\t'))
      len--;
  }
  out[len] = '\0';

  if (*p == ',') {
    data_position = p + 1;
    data_seek = 0;
  } else {
    data_position = p;
    data_seek = 1;
  }
}

static void read_statement(void)
{
  static uint8_t rbuf[132];
  static char item[128];
  struct typevalue val;
  uint8_t first = 1;

  do {
    struct typevalue subs[MAX_SUBSCRIPT];
    int n = 0, was_quoted = 0;
    uint8_t t;
    var_t v;

    if (!first)
      accept_tok(TOKENIZER_COMMA);
    first = 0;

    t = current_token;
    v = tokenizer_variable_num();
    accept_either(TOKENIZER_INTVAR, TOKENIZER_STRINGVAR);
    if (current_token == TOKENIZER_LEFTPAREN)
      n = parse_subscripts(subs);

    read_next_data_item(item, sizeof(item), &was_quoted);
    if (t == TOKENIZER_INTVAR) {
      if (was_quoted)
        ubasic_error(badtype);
      if (item[0] == '\0') {
        val.d.i = 0.0f;
      } else {
        char *endp;
        val.d.i = (value_t)strtod(item, &endp);
        while (*endp == ' ' || *endp == '\t')
          endp++;
        if (*endp != '\0')
          ubasic_error(badtype);
      }
      val.type = TYPE_INTEGER;
    } else {
      uint8_t slen = (uint8_t)strlen(item);
      rbuf[0] = slen;
      memcpy(rbuf + 1, item, slen);
      val.type = TYPE_STRING;
      val.d.p = rbuf;
    }
    ubasic_set_variable(v, &val, n, subs);
  } while (current_token == TOKENIZER_COMMA);
}

static void def_statement(void)
{
  int fn, pdepth = 0;
  uint8_t n = 0;

  accept_tok(TOKENIZER_FN);
  if (current_token != TOKENIZER_INTVAR)
    syntax_error();
  fn = tokenizer_variable_num();
  accept_tok(TOKENIZER_INTVAR);
  if (fn < 0 || fn >= MAX_FN)
    syntax_error();

  accept_tok(TOKENIZER_LEFTPAREN);
  for (;;) {
    if (n >= MAX_FN_ARGS || current_token != TOKENIZER_INTVAR)
      syntax_error();
    fn_table[fn].params[n++] = (var_t)tokenizer_variable_num();
    accept_tok(TOKENIZER_INTVAR);
    if (current_token == TOKENIZER_COMMA)
      accept_tok(TOKENIZER_COMMA);
    else
      break;
  }
  accept_tok(TOKENIZER_RIGHTPAREN);
  accept_tok(TOKENIZER_EQ);

  fn_table[fn].body_pos = tokenizer_pos();
  fn_table[fn].nargs = n;

  while (!statement_end() || pdepth > 0) {
    if (current_token == TOKENIZER_ENDOFINPUT || current_token == TOKENIZER_NL)
      break;
    if (current_token == TOKENIZER_LEFTPAREN)
      pdepth++;
    else if (current_token == TOKENIZER_RIGHTPAREN && pdepth > 0)
      pdepth--;
    tokenizer_next();
  }
}

static uint8_t on_statement(void)
{
  int idx = (int)intexpr();
  uint8_t mode;
  int target = -1, cur = 1;

  if (idx < 0)
    ubasic_error(badquant);

  accept_tok(TOKENIZER_GO);
  mode = accept_either(TOKENIZER_TO, TOKENIZER_SUB);

  for (;;) {
    int ln;
    if (current_token != TOKENIZER_NUMBER)
      syntax_error();
    ln = (int)tokenizer_num();
    accept_tok(TOKENIZER_NUMBER);
    if (cur == idx)
      target = ln;
    cur++;
    if (current_token == TOKENIZER_COMMA)
      accept_tok(TOKENIZER_COMMA);
    else
      break;
  }
  if (!statement_end())
    syntax_error();

  if (target < 0)
    return 1;

  if (mode == TOKENIZER_TO) {
    jump_linenum(target);
    return 0;
  }
  if (gosub_stack_ptr >= MAX_GOSUB_STACK_DEPTH)
    ubasic_error("GOSUB stack overflow");
  gosub_stack[gosub_stack_ptr++] = tokenizer_pos();
  jump_linenum(target);
  return 0;
}

/*---------------------------------------------------------------------------*/
static void randomize_statement(void)
{
  value_t r = 0;
  time_t t;
  /* FIXME: replace all the CR checks with TOKENIZER_EOS() or similar so we
     can deal with ':' */
  if (!statement_end())
    r = intexpr();
  if (r == 0) {
    time(&t);
#ifndef __ia16__
    srand(getpid()^getuid()^(unsigned int)t);
#else
    srand((unsigned long)(void __far *)environ % 65521u ^ (unsigned int)t);
#endif
  } else
    srand((unsigned int)r);
}

/*---------------------------------------------------------------------------*/

static void option_statement(void)
{
  value_t r;
  accept_tok(TOKENIZER_BASE);
  r = intexpr();
  if (r < 0 || r > 1)
    ubasic_error("Invalid base");
  array_base = (uint8_t)r;
}

/*---------------------------------------------------------------------------*/

static void input_statement(void)
{
  struct typevalue r;
  var_t v;
  static char buf[130];
  uint8_t t;
  uint8_t first = 1;
  int l;

  t = current_token;
  if (t == TOKENIZER_HASH) {
    int ch;
    accept_tok(TOKENIZER_HASH);
    ch = (int)intexpr();
    if (!stream_is_open(ch))
      ubasic_error("Bad file number");
    accept_tok(TOKENIZER_COMMA);
    do {
      struct typevalue s[MAX_SUBSCRIPT];
      int n = 0, was_q = 0;
      if (!first)
        accept_tok(TOKENIZER_COMMA);
      first = 0;
      t = current_token;
      v = tokenizer_variable_num();
      accept_either(TOKENIZER_INTVAR, TOKENIZER_STRINGVAR);
      if (current_token == TOKENIZER_LEFTPAREN)
        n = parse_subscripts(s);
      l = stream_read_field(ch, buf + 1, 128, &was_q);
      if (l == -2) {
        const char *p;
        ubasic_brk_flag = 0;
        write(2, "\nBREAK", 6);
        if (line_num) {
          write(2, " IN ", 4);
          p = _uitoa(line_num);
          write(2, p, strlen(p));
        }
        write(2, "\n", 1);
        ubasic_invalidate_cont();
        ended = 1;
        return;
      }
      if (l < 0)
        ubasic_error("EOF");
      if (t == TOKENIZER_INTVAR) {
        if (was_q)
          ubasic_error(badtype);
        r.type = TYPE_INTEGER;
        r.d.i = (value_t)strtod(buf + 1, NULL);
      } else {
        r.type = TYPE_STRING;
        *((uint8_t *)buf) = (uint8_t)l;
        r.d.p = (uint8_t *)buf;
      }
      ubasic_set_variable(v, &r, n, s);
    } while (current_token == TOKENIZER_COMMA);
    return;
  }
  if (t == TOKENIZER_STRING) {
    tokenizer_string_func(charout, NULL);
    tokenizer_next();
    t = current_token;
    accept_either(TOKENIZER_COMMA, TOKENIZER_SEMICOLON);
  } else {
    charout('?', NULL);
    charout(' ', NULL);
  }

  begin_input();
  /* Consider the single var allowed version of INPUT - it's saner for
     strings by far ? */
  do {
    int n = 0;
    struct typevalue s[MAX_SUBSCRIPT];
    if (!first)
      accept_either(TOKENIZER_COMMA, TOKENIZER_SEMICOLON);
    first = 0;
    t = current_token;
    v = tokenizer_variable_num();
    accept_either(TOKENIZER_INTVAR, TOKENIZER_STRINGVAR);
    if (current_token == TOKENIZER_LEFTPAREN)
      n = parse_subscripts(s);

    ubasic_flush();
    l = (int)read(0, buf + 1, 128);
    if (l < 0 && errno == EINTR) {
      const char *p;
      ubasic_brk_flag = 0;
      end_input();
      write(2, "\nBREAK", 6);
      if (line_num) {
        write(2, " IN ", 4);
        p = _uitoa(line_num);
        write(2, p, strlen(p));
      }
      write(2, "\n", 1);
      ubasic_invalidate_cont();
      ended = 1;
      return;
    }
    if (l <= 0) {
      end_input();
      ubasic_error("EOF");
    }
    buf[l + 1] = '\0';
    charreset();
    if (t == TOKENIZER_INTVAR) {
      r.type = TYPE_INTEGER;
      r.d.i = (value_t)strtod(buf + 1, NULL);
    } else {
      r.type = TYPE_STRING;
      if (l > 0 && buf[l] == '\n')
        l--;
      if (l > 0 && buf[l] == '\r')
        l--;
      *((uint8_t *)buf) = (uint8_t)l;
      r.d.p = (uint8_t *)buf;
    }
    ubasic_set_variable(v, &r, n, s);
  } while(!statement_end());
  end_input();
}

/*---------------------------------------------------------------------------*/
void restore_statement(void)
{
  int linenum = 0;
  if (!statement_end())
    linenum = intexpr();
  if (linenum) {
    struct tok_state st;
    tokenizer_save(&st);
    jump_linenum(linenum);
    data_position = tokenizer_pos();
    tokenizer_restore(&st);
  } else
    data_position = program_ptr;
  data_seek = 1;
}

/*---------------------------------------------------------------------------*/

void cls_statement(void)
{
  charreset();
  clear_display();
}

/*---------------------------------------------------------------------------*/
static void str_copy_c(uint8_t *p, char *out, size_t cap)
{
  size_t len = *p;
  if (len >= cap)
    len = cap - 1;
  memcpy(out, p + 1, len);
  out[len] = '\0';
}

static void open_statement(void)
{
  static char target[128];
  static char mode[8];
  int ch, rc;

  mode[0] = 'r';
  mode[1] = '\0';

  if (current_token == TOKENIZER_HASH) {
    /* OPEN #ch, target$ [, mode$] */
    accept_tok(TOKENIZER_HASH);
    ch = (int)intexpr();
    accept_tok(TOKENIZER_COMMA);
    str_copy_c(stringexpr(), target, sizeof(target));
    if (current_token == TOKENIZER_COMMA) {
      accept_tok(TOKENIZER_COMMA);
      str_copy_c(stringexpr(), mode, sizeof(mode));
    }
  } else {
    /* GW-BASIC form: OPEN mode$, #ch, target$ */
    str_copy_c(stringexpr(), mode, sizeof(mode));
    accept_tok(TOKENIZER_COMMA);
    if (current_token == TOKENIZER_HASH)
      accept_tok(TOKENIZER_HASH);
    ch = (int)intexpr();
    accept_tok(TOKENIZER_COMMA);
    str_copy_c(stringexpr(), target, sizeof(target));
  }

  rc = stream_open(ch, target, mode);
  if (rc == -1)
    ubasic_error("Bad file number");
  if (rc < 0)
    ubasic_error("Cannot open");
}

static void close_statement(void)
{
  if (statement_end()) {
    stream_close_all();
    return;
  }
  for (;;) {
    int ch;
    if (current_token == TOKENIZER_HASH)
      accept_tok(TOKENIZER_HASH);
    ch = (int)intexpr();
    if (stream_close(ch) < 0)
      ubasic_error("Bad file number");
    if (current_token == TOKENIZER_COMMA)
      accept_tok(TOKENIZER_COMMA);
    else
      break;
  }
}

static void line_input_statement(void)
{
  static char buf[256];
  struct typevalue r;
  struct typevalue s[MAX_SUBSCRIPT];
  var_t v;
  int n = 0, ch = 0, l = 0;

  accept_tok(TOKENIZER_INPUT);
  if (current_token == TOKENIZER_HASH) {
    accept_tok(TOKENIZER_HASH);
    ch = (int)intexpr();
    if (!stream_is_open(ch))
      ubasic_error("Bad file number");
    accept_tok(TOKENIZER_COMMA);
  } else if (current_token == TOKENIZER_STRING) {
    tokenizer_string_func(charout, NULL);
    tokenizer_next();
    accept_either(TOKENIZER_SEMICOLON, TOKENIZER_COMMA);
  }

  v = tokenizer_variable_num();
  accept_tok(TOKENIZER_STRINGVAR);
  if (current_token == TOKENIZER_LEFTPAREN)
    n = parse_subscripts(s);

  if (ch > 0) {
    l = stream_read_line(ch, buf + 1, 254);
    if (l == -2) {
      const char *p;
      ubasic_brk_flag = 0;
      write(2, "\nBREAK", 6);
      if (line_num) {
        write(2, " IN ", 4);
        p = _uitoa(line_num);
        write(2, p, strlen(p));
      }
      write(2, "\n", 1);
      ubasic_invalidate_cont();
      ended = 1;
      return;
    }
    if (l < 0)
      ubasic_error("EOF");
  } else {
    begin_input();
    ubasic_flush();
    l = 0;
    for (;;) {
      char c;
      int rc = (int)read(0, &c, 1);
      if (rc < 0 && errno == EINTR) {
        const char *p;
        ubasic_brk_flag = 0;
        end_input();
        write(2, "\nBREAK", 6);
        if (line_num) {
          write(2, " IN ", 4);
          p = _uitoa(line_num);
          write(2, p, strlen(p));
        }
        write(2, "\n", 1);
        ubasic_invalidate_cont();
        ended = 1;
        return;
      }
      if (rc <= 0) {
        if (l == 0) {
          end_input();
          ubasic_error("EOF");
        }
        break;
      }
      if (c == '\n')
        break;
      if (c == '\r')
        continue;
      if (l < 254)
        buf[1 + l++] = c;
    }
    charreset();
    end_input();
  }

  buf[0] = (uint8_t)l;
  r.type = TYPE_STRING;
  r.d.p = (uint8_t *)buf;
  ubasic_set_variable(v, &r, n, s);
}

void dim_statement(void)
{
  var_t v = tokenizer_variable_num();
  int16_t s1, s2 = 1;
  int n = 1;

  accept_either(TOKENIZER_STRINGVAR, TOKENIZER_INTVAR);

  /* For now A-Z/A-Z$ only */
  if ((v & ~STRINGFLAG) > 25)
    ubasic_error("invalid array name");

  accept_tok(TOKENIZER_LEFTPAREN);
  s1 = (int16_t)intexpr();
  if (accept_either(TOKENIZER_RIGHTPAREN, TOKENIZER_COMMA) == TOKENIZER_COMMA) {
    s2 = (int16_t)intexpr();
    n = 2;
    accept_tok(TOKENIZER_RIGHTPAREN);
  }

  if (s1 <= 0 || s2 <= 0 || (uint32_t)s1 * (uint32_t)s2 > 8192u)
    ubasic_error(badsubscript);

  if (v & STRINGFLAG) {
    uint8_t **p;
    uint16_t total = (uint16_t)(s1 * s2);
    v &= ~STRINGFLAG;
    if (stringsubs[v] || strings[v] != nullstr)
      ubasic_error(redimension);
    p = calloc(total, sizeof(uint8_t *));
    if (!p)
      ubasic_error(outofmemory);
    stringsubs[v] = n;
    stringdim[v][0] = s1;
    stringdim[v][1] = s2;
    strings[v] = (uint8_t *)p;
    for (n = 0; n < total; n++)
      *p++ = nullstr;
  } else {
    uint16_t total = (uint16_t)(s1 * s2);
    if (variablesubs[v])
      ubasic_error(redimension);
    vararrays[v] = calloc(total, sizeof(value_t));
    if (!vararrays[v])
      ubasic_error(outofmemory);
    variablesubs[v] = n;
    vardim[v][0] = s1;
    vardim[v][1] = s2;
  }
}
/*---------------------------------------------------------------------------*/
static uint8_t statement(void)
{
  int token;

  if (ubasic_brk_flag) {
    const char *p;
    ubasic_brk_flag = 0;
    ubasic_flush();
    write(2, "\nBREAK", 6);
    if (line_num) {
      write(2, " IN ", 4);
      p = _uitoa(line_num);
      write(2, p, strlen(p));
    }
    write(2, "\n", 1);
    if (line_num && running_from_store()) {
      cont_pos = tokenizer_pos();
      cont_line = line_num;
      cont_midline = 1;
      can_cont = 1;
    } else {
      ubasic_invalidate_cont();
    }
    ended = 1;
    return 0;
  }

  string_temp_free();

  token = current_token;
  /* LET may be omitted.. */
  if (token != TOKENIZER_INTVAR && token != TOKENIZER_STRINGVAR)
    accept_tok(token);

  switch(token) {
  case TOKENIZER_QUESTION:
  case TOKENIZER_PRINT:
    print_statement();
    break;
  case TOKENIZER_IF:
    if_statement();
    /* The IF statement ate the rest of the line for us if needed */
    return 0;
  case TOKENIZER_GO:
    go_statement();
    return 0;
  case TOKENIZER_RETURN:
    return_statement();
    break;
  case TOKENIZER_FOR:
    for_statement();
    break;
  case TOKENIZER_POKE:
    poke_statement();
    break;
  case TOKENIZER_NEXT:
    next_statement();
    break;
  case TOKENIZER_STOP:
    stop_statement();
    return 0;
  case TOKENIZER_END:
    end_statement();
    return 0;
  case TOKENIZER_REM:
    rem_statement();
    break;
  case TOKENIZER_DATA:
    data_statement();
    break;
  case TOKENIZER_RANDOMIZE:
    randomize_statement();
    break;
  case TOKENIZER_OPTION:
    option_statement();
    break;
  case TOKENIZER_INPUT:
    input_statement();
    break;
  case TOKENIZER_RESTORE:
    restore_statement();
    break;
  case TOKENIZER_DIM:
    dim_statement();
    break;
  case TOKENIZER_CLS:
    cls_statement();
    break;
  case TOKENIZER_READ:
    read_statement();
    break;
  case TOKENIZER_DEF:
    def_statement();
    break;
  case TOKENIZER_ON:
    return on_statement();
  case TOKENIZER_OPEN:
    open_statement();
    break;
  case TOKENIZER_CLOSE:
    close_statement();
    break;
  case TOKENIZER_LINE:
    line_input_statement();
    break;
  case TOKENIZER_LET:
  case TOKENIZER_STRINGVAR:
  case TOKENIZER_INTVAR:
    let_statement();
    break;
  default:
    DEBUG_PRINTF("ubasic.c: statement(): not implemented %d\n", token);
    syntax_error();
  }
  return 1;
}

static uint8_t statementgroup(void)
{
  uint8_t t;
  uint8_t n;
  while((n = statement())) {
    DEBUG_PRINTF("next statement %d\n", current_token);
    t = current_token;
    if (t == TOKENIZER_COLON)
      accept_tok(TOKENIZER_COLON);
    else
      break;
  }
  return n;
}

static void statements(void)
{
  if (statementgroup()) {
    if (current_token == TOKENIZER_ELSE)
      tokenizer_newline();
    if (current_token == TOKENIZER_NL)
      accept_tok(TOKENIZER_NL);
  }
}

/*---------------------------------------------------------------------------*/
static void line_statements(void)
{
  line_num = tokenizer_num();
  DEBUG_PRINTF("----------- Line number %d ---------\n", line_num);
  if (!running_from_store())
    index_add(line_num, tokenizer_pos());
  accept_tok(TOKENIZER_NUMBER);
  statements();
  return;
}
/*---------------------------------------------------------------------------*/

/*---------------------------------------------------------------------------*/
void ubasic_run(void)
{
  if(tokenizer_finished()) {
    DEBUG_PRINTF("uBASIC program finished\n");
    return;
  }

  line_statements();
}
/*---------------------------------------------------------------------------*/
int ubasic_finished(void)
{
  return ended || tokenizer_finished();
}
/*---------------------------------------------------------------------------*/
void *ubasic_find_variable(int varnum, struct typevalue *value,
                                    int nsubs, struct typevalue *subs)
{
  if (varnum & STRINGFLAG) {
    uint8_t **ap;
    varnum &= ~STRINGFLAG;
    value->type = TYPE_STRING;
    /* for now A$-Z$ only */
    if (varnum > 25)
      ubasic_error("invalid string");
    if (stringsubs[varnum] != nsubs)
      ubasic_error(badsubscript);
    if (nsubs == 0)
      return &strings[varnum];
    ap = (uint8_t **)strings[varnum];
    range_check(subs, stringdim[varnum][0]);
    if (nsubs == 1)
      return &ap[(int)subs->d.i];
    range_check(subs+1, stringdim[varnum][1]);
    return &ap[(int)subs->d.i * (int)stringdim[varnum][1] + (int)subs[1].d.i];
  } else if(varnum >= 0 && varnum < MAX_VARNUM) {
    value_t *ap;
    value->type = TYPE_INTEGER;
    if ((varnum > 25 && nsubs) || variablesubs[varnum] != nsubs)
      ubasic_error(badsubscript);
    if (nsubs == 0)
      return &variables[varnum];
    ap = (value_t *)vararrays[varnum];
    range_check(subs, vardim[varnum][0]);
    if (nsubs == 1)
      return &ap[(int)subs->d.i];
    range_check(subs+1, vardim[varnum][1]);
    return &ap[(int)subs->d.i * (int)vardim[varnum][1] + (int)subs[1].d.i];
  } else
    ubasic_error("badv");
  exit(1);	/* To shut up gcc */
}

void ubasic_get_variable(int varnum, struct typevalue *value,
                                    int nsubs, struct typevalue *subs)
{
  void *v = ubasic_find_variable(varnum, value, nsubs, subs);
  if (value->type == TYPE_INTEGER)
    value->d.i = *(value_t *)v;
  else
    value->d.p  = *(uint8_t **)v;
}
/*---------------------------------------------------------------------------*/
/* This helper will change once we try and stamp out malloc but will do for
   the moment */
static uint8_t *string_save(uint8_t *p)
{
  uint8_t *b = malloc(*p + 1);
  if (b == NULL)
    ubasic_error(outofmemory);
  memcpy(b, p, *p + 1);
  return b;
}

void ubasic_set_variable(int varnum, struct typevalue *value,
                          int nsubs, struct typevalue *subs)
{
  void *p;
  if (varnum & STRINGFLAG)
    typecheck_string(value);
  else
    typecheck_int(value);

  p = ubasic_find_variable(varnum, value, nsubs, subs);

  if (varnum & STRINGFLAG) {
    uint8_t **s = p;
    if (*s != nullstr)
      free(*s);
    *s = string_save(value->d.p);
  } else {
    *(value_t *)p = value->d.i;
  }
}
/*---------------------------------------------------------------------------*/

void ubasic_goto_line(line_t linenum)
{
  jump_linenum((int)linenum);
}

void ubasic_exec_immediate(const char *stmt_line)
{
  const char *saved_prog = program_ptr;
  const char *saved_cpos = cont_pos;
  line_t saved_cline = cont_line;
  uint8_t saved_cmid = cont_midline;
  uint8_t saved_ccont = can_cont;
  const char *st = store_text();

  if (!vars_inited)
    ubasic_clear_vars();

  program_ptr = st;
  if (!data_position) {
    data_position = st;
    data_seek = 1;
  }
  line_num = 0;
  ended = 0;
  expr_depth = 0;
  tokenizer_init(stmt_line);
  statements();

  /* If immediate statement jumped (GOTO/GOSUB) into stored program, run it */
  if (!ended && store_text_len() > 0 &&
      tokenizer_pos() >= st &&
      tokenizer_pos() < st + store_text_len()) {
    while (!ubasic_finished())
      ubasic_run();
  } else {
    program_ptr = saved_prog ? saved_prog : st;
    if (saved_ccont) {
      cont_pos = saved_cpos;
      cont_line = saved_cline;
      cont_midline = saved_cmid;
      can_cont = 1;
    }
  }
  ubasic_flush();
}

int ubasic_can_cont(void)
{
  return can_cont && cont_pos != NULL;
}

void ubasic_cont(void)
{
  uint8_t mid;
  if (!ubasic_can_cont())
    ubasic_error("Can't continue");
  program_ptr = store_text();
  ended = 0;
  expr_depth = 0;
  can_cont = 0;
  mid = cont_midline;
  line_num = cont_line;
  tokenizer_goto(cont_pos);
  if (mid)
    statements();
  while (!ubasic_finished())
    ubasic_run();
  ubasic_flush();
}
