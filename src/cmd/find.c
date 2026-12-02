#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

#define MAX_DEPTH       12
#define MAX_STACK       32
#define MAX_DIR_ENTS    64
#define MAX_PATH_LEN    80
#define MAX_TOKENS      32
#define MAX_START_PATHS 8
#define MAX_PAT_POOL    256

enum {
  TOK_NAME = 1,
  TOK_TYPE,
  TOK_SIZE,
  TOK_EMPTY,
  TOK_PRINT,
  TOK_LS,
  TOK_NOT,
  TOK_AND,
  TOK_OR,
  TOK_LPAREN,
  TOK_RPAREN
};

enum {
  CMP_EQ = 0,
  CMP_GT = 1,
  CMP_LT = 2
};

typedef struct {
  uint8_t kind;
  uint8_t cmp;         /* CMP_EQ, CMP_GT, CMP_LT for TOK_SIZE */
  uint8_t want_dir;    /* 1 = 'd', 0 = 'f' for TOK_TYPE */
  const char *str_val; /* pattern for TOK_NAME */
  uint32_t size_bytes; /* threshold for TOK_SIZE */
} expr_tok_t;

typedef struct {
  char path[MAX_PATH_LEN];
  uint8_t depth;
} dir_frame_t;

static expr_tok_t tokens[MAX_TOKENS];
static int num_tokens = 0;

static char pat_pool[MAX_PAT_POOL];
static size_t pat_pool_used = 0;

static dir_frame_t dir_stack[MAX_STACK];
static sd_dirent_t level_ents[MAX_DIR_ENTS];
static const char *start_paths[MAX_START_PATHS];
static int num_start_paths = 0;

static char cur_dir_buf[MAX_PATH_LEN];
static char child_path_buf[MAX_PATH_LEN];

static int opt_maxdepth;
static int opt_mindepth = 0;
static int has_explicit_action = 0;
static int any_error = 0;

static void print_ulong_padded(unsigned long v, int width) {
  char buf[12];
  int i = 0;
  int pad;
  if (v == 0) {
    buf[i++] = '0';
  } else {
    while (v > 0) {
      buf[i++] = (char)('0' + (v % 10UL));
      v /= 10UL;
    }
  }
  for (pad = i; pad < width; pad++) {
    putchar(' ');
  }
  while (i > 0) {
    putchar(buf[--i]);
  }
}

static const char *strip_quotes(const char *s) {
  size_t len = strlen(s);
  if (len >= 2 && ((s[0] == '\'' && s[len - 1] == '\'') ||
                   (s[0] == '"' && s[len - 1] == '"'))) {
    size_t inner = len - 2;
    if (pat_pool_used + inner + 1 <= MAX_PAT_POOL) {
      char *dst = &pat_pool[pat_pool_used];
      memcpy(dst, s + 1, inner);
      dst[inner] = '\0';
      pat_pool_used += inner + 1;
      return dst;
    }
  }
  return s;
}

/* Case-insensitive 8.3 / shell glob match ('*' and '?') */
static int glob_match(const char *pat, const char *str) {
  const char *star_p = NULL;
  const char *star_s = NULL;

  while (*str) {
    char pc = *pat;
    char sc = *str;
    if (pc >= 'a' && pc <= 'z') pc = (char)(pc - 0x20);
    if (sc >= 'a' && sc <= 'z') sc = (char)(sc - 0x20);

    if (pc == '*') {
      star_p = pat++;
      star_s = str;
    } else if (pc == '?' || pc == sc) {
      pat++;
      str++;
    } else if (star_p) {
      pat = star_p + 1;
      str = ++star_s;
    } else {
      return 0;
    }
  }
  while (*pat == '*') {
    pat++;
  }
  return (*pat == '\0');
}

static void join_path(char *dst, size_t dst_sz, const char *dir, const char *name) {
  size_t pos = 0;
  if (dir && dir[0] != '\0' && !(dir[0] == '.' && dir[1] == '\0')) {
    while (*dir && pos + 1 < dst_sz) {
      dst[pos++] = *dir++;
    }
    if (pos > 0 && dst[pos - 1] != '/' && pos + 1 < dst_sz) {
      dst[pos++] = '/';
    }
  }
  while (*name && pos + 1 < dst_sz) {
    dst[pos++] = *name++;
  }
  dst[pos] = '\0';
}

static const char *path_basename(const char *path) {
  const char *base = path;
  const char *p = path;
  while (*p) {
    if (*p == '/' || *p == '\\') {
      if (p[1] != '\0') {
        base = p + 1;
      }
    }
    p++;
  }
  return base;
}

static int parse_size_arg(const char *s, uint8_t *out_cmp, uint32_t *out_bytes) {
  uint32_t val = 0;
  uint32_t mult = 512UL;

  if (*s == '+') {
    *out_cmp = CMP_GT;
    s++;
  } else if (*s == '-') {
    *out_cmp = CMP_LT;
    s++;
  } else {
    *out_cmp = CMP_EQ;
  }

  if (*s < '0' || *s > '9') {
    return 0;
  }
  while (*s >= '0' && *s <= '9') {
    val = val * 10UL + (uint32_t)(*s - '0');
    s++;
  }

  if (*s == 'c' || *s == 'C') {
    mult = 1UL;
    s++;
  } else if (*s == 'k' || *s == 'K') {
    mult = 1024UL;
    s++;
  } else if (*s == 'b' || *s == 'B') {
    mult = 512UL;
    s++;
  }

  if (*s != '\0') {
    return 0;
  }
  *out_bytes = val * mult;
  return 1;
}

static int parse_uint(const char *s, int *out_val) {
  int v = 0;
  if (*s < '0' || *s > '9') {
    return 0;
  }
  while (*s >= '0' && *s <= '9') {
    v = v * 10 + (*s - '0');
    s++;
  }
  if (*s != '\0') {
    return 0;
  }
  *out_val = v;
  return 1;
}

/* Check whether a directory has zero entries (ignoring '.' and '..') */
static int is_dir_empty(const char *dir_path) {
  sd_dirent_t ent;
  int empty = 1;

  if (sd_opendir(dir_path) != 0) {
    return 0;
  }
  while (sd_readdir(&ent) > 0) {
    if (ent.name[0] == '.' &&
        (ent.name[1] == '\0' || (ent.name[1] == '.' && ent.name[2] == '\0'))) {
      continue;
    }
    empty = 0;
    break;
  }
  sd_closedir();
  return empty;
}

static void run_action_print(const char *full_path) {
  puts(full_path[0] ? full_path : ".");
}

static void run_action_ls(const char *full_path, const sd_dirent_t *ent) {
  if ((ent->attr & 0x10)) {
    fputs("  <DIR>   ", stdout);
  } else {
    print_ulong_padded((unsigned long)(ent->size), 8);
    fputs("  ", stdout);
  }
  puts(full_path[0] ? full_path : ".");
}

/* Recursive-descent expression evaluator */
typedef struct {
  int pos;
  int known_empty; /* -1 = unknown, 0 = non-empty, 1 = empty */
  const char *full_path;
  const char *base_name;
  const sd_dirent_t *ent;
} eval_ctx_t;

static int eval_or(eval_ctx_t *ctx);

static int eval_primary(eval_ctx_t *ctx) {
  const expr_tok_t *t;
  const sd_dirent_t *ent = ctx->ent;
  int is_dir = ((ent->attr & 0x10)) ? 1 : 0;

  if (ctx->pos >= num_tokens) {
    return 1;
  }
  t = &tokens[ctx->pos];

  if (t->kind == TOK_LPAREN) {
    int res;
    ctx->pos++;
    res = eval_or(ctx);
    if (ctx->pos < num_tokens && tokens[ctx->pos].kind == TOK_RPAREN) {
      ctx->pos++;
    }
    return res;
  }

  ctx->pos++;
  switch (t->kind) {
    case TOK_NAME:
      return glob_match(t->str_val, ctx->base_name);

    case TOK_TYPE:
      return t->want_dir ? is_dir : !is_dir;

    case TOK_SIZE: {
      uint32_t sz;
      if (is_dir) {
        return 0;
      }
      sz = (uint32_t)(ent->size);
      if (t->cmp == CMP_GT) return sz > t->size_bytes;
      if (t->cmp == CMP_LT) return sz < t->size_bytes;
      return sz == t->size_bytes;
    }

    case TOK_EMPTY:
      if (is_dir) {
        if (ctx->known_empty >= 0) {
          return ctx->known_empty;
        }
        return is_dir_empty(ctx->full_path);
      }
      return ((uint32_t)(ent->size)) == 0UL;

    case TOK_PRINT:
      run_action_print(ctx->full_path);
      return 1;

    case TOK_LS:
      run_action_ls(ctx->full_path, ent);
      return 1;

    default:
      return 0;
  }
}

static int eval_not(eval_ctx_t *ctx) {
  if (ctx->pos < num_tokens && tokens[ctx->pos].kind == TOK_NOT) {
    ctx->pos++;
    return !eval_not(ctx);
  }
  return eval_primary(ctx);
}

static int eval_and(eval_ctx_t *ctx) {
  int res = eval_not(ctx);
  while (ctx->pos < num_tokens) {
    uint8_t k = tokens[ctx->pos].kind;
    if (k == TOK_OR || k == TOK_RPAREN) {
      break;
    }
    if (k == TOK_AND) {
      ctx->pos++;
    }
    if (!res) {
      /* Short-circuit: skip next unary expression */
      int parens = 0;
      while (ctx->pos < num_tokens && tokens[ctx->pos].kind == TOK_NOT) {
        ctx->pos++;
      }
      if (ctx->pos < num_tokens && tokens[ctx->pos].kind == TOK_LPAREN) {
        parens = 1;
        ctx->pos++;
        while (ctx->pos < num_tokens && parens > 0) {
          if (tokens[ctx->pos].kind == TOK_LPAREN) parens++;
          else if (tokens[ctx->pos].kind == TOK_RPAREN) parens--;
          ctx->pos++;
        }
      } else if (ctx->pos < num_tokens) {
        ctx->pos++;
      }
    } else {
      res = eval_not(ctx);
    }
  }
  return res;
}

static int eval_or(eval_ctx_t *ctx) {
  int res = eval_and(ctx);
  while (ctx->pos < num_tokens && tokens[ctx->pos].kind == TOK_OR) {
    ctx->pos++;
    if (res) {
      int parens = 0;
      while (ctx->pos < num_tokens) {
        uint8_t k = tokens[ctx->pos].kind;
        if (parens == 0 && (k == TOK_OR || k == TOK_RPAREN)) {
          break;
        }
        if (k == TOK_LPAREN) parens++;
        else if (k == TOK_RPAREN) parens--;
        ctx->pos++;
      }
    } else {
      res = eval_and(ctx);
    }
  }
  return res;
}

static void evaluate_entry(const char *full_path, const char *base_name,
                           const sd_dirent_t *ent, int depth, int known_empty) {
  eval_ctx_t ctx;
  int matched;

  if (depth < opt_mindepth) {
    return;
  }

  ctx.pos = 0;
  ctx.known_empty = known_empty;
  ctx.full_path = full_path;
  ctx.base_name = base_name;
  ctx.ent = ent;

  matched = (num_tokens == 0) ? 1 : eval_or(&ctx);
  if (matched && !has_explicit_action) {
    run_action_print(full_path);
  }
}

static void normalize_start_path(const char *in, char *out, size_t out_sz) {
  size_t len = strlen(in);
  if (len == 0 || (len == 1 && in[0] == '.')) {
    out[0] = '\0';
    return;
  }
  if (len >= out_sz) {
    len = out_sz - 1;
  }
  memcpy(out, in, len);
  out[len] = '\0';
  while (len > 1 && (out[len - 1] == '/' || out[len - 1] == '\\')) {
    out[--len] = '\0';
  }
}

static void traverse_root(const char *raw_root) {
  char root_path[MAX_PATH_LEN];
  sd_dirent_t root_ent;
  int sp = 0;

  normalize_start_path(raw_root, root_path, sizeof(root_path));

  strcpy(dir_stack[0].path, root_path);
  dir_stack[0].depth = 0;
  sp = 1;

  while (sp > 0) {
    uint8_t cur_depth;
    int nents = 0;
    int i;

    sp--;
    strcpy(cur_dir_buf, dir_stack[sp].path);
    cur_depth = dir_stack[sp].depth;

    if (sd_opendir(cur_dir_buf) != 0) {
      if (cur_depth == 0) {
        printf("NOT FOUND: %s\n", raw_root);
      }
      any_error = 1;
      continue;
    }
    while (nents < MAX_DIR_ENTS && sd_readdir(&level_ents[nents]) > 0) {
      const char *nm = level_ents[nents].name;
      if (nm[0] == '.' && (nm[1] == '\0' || (nm[1] == '.' && nm[2] == '\0'))) {
        continue;
      }
      nents++;
    }
    sd_closedir();

    /* Evaluate starting root directory at depth 0 using already-known emptiness */
    if (cur_depth == 0) {
      memset(&root_ent, 0, sizeof(root_ent));
#ifdef SDDOS_ENT_HAS_IS_DIR
      root_ent.is_dir = 1;
#else
      root_ent.attr = 0x10;
#endif
      if (root_path[0] == '\0') {
        strcpy(root_ent.name, ".");
        evaluate_entry(".", ".", &root_ent, 0, (nents == 0) ? 1 : 0);
      } else {
        const char *b = path_basename(root_path);
        strncpy(root_ent.name, b, sizeof(root_ent.name) - 1);
        evaluate_entry(root_path, root_ent.name, &root_ent, 0, (nents == 0) ? 1 : 0);
      }
      if (opt_maxdepth == 0) {
        return;
      }
    }

    /* Evaluate children in directory order */
    for (i = 0; i < nents; i++) {
      sd_dirent_t *ent = &level_ents[i];
      uint8_t child_depth = (uint8_t)(cur_depth + 1);

      join_path(child_path_buf, sizeof(child_path_buf), cur_dir_buf, ent->name);
      evaluate_entry(child_path_buf, ent->name, ent, child_depth, -1);
    }

    /* Push subdirectories in reverse order so DFS pops them in directory order */
    if ((int)(cur_depth + 1) < MAX_DEPTH &&
        (opt_maxdepth < 0 || (int)(cur_depth + 1) < opt_maxdepth)) {
      for (i = nents - 1; i >= 0; i--) {
        sd_dirent_t *ent = &level_ents[i];
        if ((ent->attr & 0x10)) {
          if (sp < MAX_STACK) {
            join_path(dir_stack[sp].path, MAX_PATH_LEN, cur_dir_buf, ent->name);
            dir_stack[sp].depth = (uint8_t)(cur_depth + 1);
            sp++;
          }
        }
      }
    }
  }
}

static void print_usage(void) {
  puts("USAGE: FIND [path...] [expression]");
  puts("  tests:  -name PAT  -iname PAT  -type f|d  -size [+|-]N[c|k]  -empty");
  puts("  depth:  -maxdepth N  -mindepth N");
  puts("  ops:    ! | -not   -a | -and   -o | -or   ( )");
  puts("  action: -print (default)  -ls");
}

int main(int argc, char **argv) {
  int i = 1;
  int paren_depth = 0;

  opt_maxdepth = -1;

  while (i < argc) {
    const char *arg = argv[i];
    if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
      print_usage();
      return 0;
    }
    if (arg[0] == '-' || strcmp(arg, "!") == 0 || strcmp(arg, "(") == 0 || strcmp(arg, ")") == 0) {
      break;
    }
    if (num_start_paths >= MAX_START_PATHS) {
      puts("TOO MANY PATHS");
      return 2;
    }
    start_paths[num_start_paths++] = arg;
    i++;
  }

  if (num_start_paths == 0) {
    start_paths[num_start_paths++] = ".";
  }

  while (i < argc) {
    const char *arg = argv[i];
    expr_tok_t *t;

    if (strcmp(arg, "-maxdepth") == 0) {
      if (++i >= argc || !parse_uint(argv[i], &opt_maxdepth)) {
        puts("BAD -maxdepth");
        return 2;
      }
      i++;
      continue;
    }
    if (strcmp(arg, "-mindepth") == 0) {
      if (++i >= argc || !parse_uint(argv[i], &opt_mindepth)) {
        puts("BAD -mindepth");
        return 2;
      }
      i++;
      continue;
    }

    if (num_tokens >= MAX_TOKENS) {
      puts("EXPR TOO LONG");
      return 2;
    }
    t = &tokens[num_tokens];
    memset(t, 0, sizeof(*t));

    if (strcmp(arg, "-name") == 0 || strcmp(arg, "-iname") == 0) {
      if (++i >= argc) {
        puts("MISSING -name ARG");
        return 2;
      }
      t->kind = TOK_NAME;
      t->str_val = strip_quotes(argv[i++]);
    } else if (strcmp(arg, "-type") == 0) {
      if (++i >= argc) {
        puts("MISSING -type ARG");
        return 2;
      }
      t->kind = TOK_TYPE;
      if (strcmp(argv[i], "d") == 0) {
        t->want_dir = 1;
      } else if (strcmp(argv[i], "f") == 0) {
        t->want_dir = 0;
      } else {
        puts("BAD -type (USE f OR d)");
        return 2;
      }
      i++;
    } else if (strcmp(arg, "-size") == 0) {
      if (++i >= argc || !parse_size_arg(argv[i], &t->cmp, &t->size_bytes)) {
        puts("BAD -size");
        return 2;
      }
      t->kind = TOK_SIZE;
      i++;
    } else if (strcmp(arg, "-empty") == 0) {
      t->kind = TOK_EMPTY;
      i++;
    } else if (strcmp(arg, "-print") == 0) {
      t->kind = TOK_PRINT;
      has_explicit_action = 1;
      i++;
    } else if (strcmp(arg, "-ls") == 0) {
      t->kind = TOK_LS;
      has_explicit_action = 1;
      i++;
    } else if (strcmp(arg, "!") == 0 || strcmp(arg, "-not") == 0) {
      t->kind = TOK_NOT;
      i++;
    } else if (strcmp(arg, "-a") == 0 || strcmp(arg, "-and") == 0) {
      t->kind = TOK_AND;
      i++;
    } else if (strcmp(arg, "-o") == 0 || strcmp(arg, "-or") == 0) {
      t->kind = TOK_OR;
      i++;
    } else if (strcmp(arg, "(") == 0) {
      t->kind = TOK_LPAREN;
      paren_depth++;
      i++;
    } else if (strcmp(arg, ")") == 0) {
      if (paren_depth <= 0) {
        puts("UNMATCHED )");
        return 2;
      }
      t->kind = TOK_RPAREN;
      paren_depth--;
      i++;
    } else {
      printf("UNKNOWN PREDICATE: %s\n", arg);
      return 2;
    }
    num_tokens++;
  }

  if (paren_depth != 0) {
    puts("UNMATCHED (");
    return 2;
  }

  for (i = 0; i < num_start_paths; i++) {
    traverse_root(start_paths[i]);
  }

  return any_error ? 2 : 0;
}
