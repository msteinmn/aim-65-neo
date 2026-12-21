/*
 * Assembler.
 * Command line processing
 * and main driver.
 *
 * FIXME: normal Unix as option parsing.
 */
#include "as.h"
#include <unistd.h>

FILE	*ifp;
FILE	*ofp;
FILE	*lfp;
char	eb[NERR];
char	ib[NINPUT];
char	lb[NINPUT];
char	*cp;
char	*ep;
char	*ip;
char	*fname;
char 	*listname;
VALUE	dot[OSEG];
int	segment = 1;
SYM	*phash[NHASH];
SYM	*uhash[NHASH];
int	pass;
int	line;
jmp_buf	env;
int	debug_write = 1 ;
int	noobj;
int	cpu_flags = ARCH_CPUFLAGS;

static void usage(void)
{
	fprintf(stderr, "as [-o object.o] source.s.\n");
	exit(1);
}

static void oom(void)
{
	fprintf(stderr, "Out of memory.\n");
	exit(1);
}

static char *xstrdup(const char *p)
{
	char *n = strdup(p);
	if (!n)
		oom();
	return n;
}

#define MAX_INC_DEPTH 8
struct inc_frame {
	FILE *fp;
	char *fname;
	int line;
};
static struct inc_frame inc_stack[MAX_INC_DEPTH];
static int inc_depth;

#define MAX_INC_DIRS 16
static const char *inc_dirs[MAX_INC_DIRS];
static int num_inc_dirs;

static void add_inc_dir(const char *dir)
{
    if (num_inc_dirs < MAX_INC_DIRS)
        inc_dirs[num_inc_dirs++] = dir;
}

FILE *open_search_file(const char *path, const char *mode)
{
    FILE *fp;
    char full[256];
    int i;

    fp = fopen(path, mode);
    if (fp != NULL || path[0] == '/')
        return fp;
    if (fname != NULL) {
        char *slash = strrchr(fname, '/');
        if (slash != NULL) {
            size_t dlen = (size_t)(slash - fname + 1);
            if (dlen + strlen(path) + 1 < sizeof(full)) {
                memcpy(full, fname, dlen);
                strcpy(full + dlen, path);
                fp = fopen(full, mode);
                if (fp != NULL)
                    return fp;
            }
        }
    }
    for (i = 0; i < num_inc_dirs; i++) {
        size_t dlen = strlen(inc_dirs[i]);
        if (dlen + strlen(path) + 2 < sizeof(full)) {
            memcpy(full, inc_dirs[i], dlen);
            full[dlen] = '/';
            strcpy(full + dlen + 1, path);
            fp = fopen(full, mode);
            if (fp != NULL)
                return fp;
        }
    }
    return NULL;
}

void include_push(const char *path)
{
    FILE *fp;
    if (inc_depth >= MAX_INC_DEPTH) {
        fprintf(stderr, "%s: %d: .include nested too deeply\n", fname, line);
        noobj = 1;
        return;
    }
    fp = open_search_file(path, "r");
    if (fp == NULL) {
        fprintf(stderr, "%s: %d: cannot open include '%s'\n", fname, line, path);
        noobj = 1;
        return;
    }
    inc_stack[inc_depth].fp = ifp;
    inc_stack[inc_depth].fname = fname;
    inc_stack[inc_depth].line = line + 1;
    inc_depth++;
    ifp = fp;
    fname = xstrdup(path);
    line = 0;	/* incremented to 1 at end of current line */
}


/* Local label scope & numeric label counters (reset each pass) */
unsigned int local_scope_id;
unsigned int num_def_count[10];

void mangle_local_id(char *id)
{
    char tmp[NCPS + 12];
    char scoped_full[80];
    char name[NCPS + 1];
    const char *full_tail;
    int i, n;

    memcpy(name, id, NCPS);
    name[NCPS] = '\0';
    memset(tmp, 0, sizeof(tmp));
    n = snprintf(tmp, sizeof(tmp), ".%04X.", local_scope_id & 0xFFFFU);
    for (i = 1; name[i] != '\0' && n < NCPS; i++)
        tmp[n++] = name[i];
    memcpy(id, tmp, NCPS);
    full_tail = (last_full_id[0] == '.') ? (last_full_id + 1) : (name + 1);
    if (strlen(full_tail) > (size_t)(NCPS - 6)) {
        snprintf(scoped_full, sizeof(scoped_full), ".%04X.%s",
            local_scope_id & 0xFFFFU, full_tail);
        check_trunc_collision(id, scoped_full);
    }
}

void make_num_label(char *id, int digit, unsigned int occ)
{
char tmp[NCPS + 12];

memset(tmp, 0, sizeof(tmp));
snprintf(tmp, sizeof(tmp), ".%d#%04X", digit, occ & 0xFFFFU);
memcpy(id, tmp, NCPS);
}

/* Macro definitions & expansion stack */
#define MAX_MAC_ARGS  9
#define MAX_MAC_DEPTH 8

struct macro_line {
char *text;
struct macro_line *next;
};

struct macro_def {
char name[NCPS + 1];
int nparams;
char *params[MAX_MAC_ARGS];
struct macro_line *lines;
struct macro_def *next;
uint8_t defpass;
};

struct macro_frame {
struct macro_def *def;
struct macro_line *cur;
struct macro_line *rept_head;
uint32_t rept_rem;
int is_rept;
int argc;
char *argv[MAX_MAC_ARGS];
unsigned int call_id;
};

static struct macro_def *macro_list;
static struct macro_frame macro_stack[MAX_MAC_DEPTH];
static int macro_depth;
static unsigned int macro_call_seq;
int cur_line_is_macro;

const char *macro_current_name(void)
{
    int i;
    if (!cur_line_is_macro)
        return NULL;
    for (i = macro_depth - 1; i >= 0; i--) {
        if (!macro_stack[i].is_rept && macro_stack[i].def != NULL)
            return macro_stack[i].def->name;
    }
    return NULL;
}

#define MAX_COND_DEPTH 16
#define COND_PARENT 1
#define COND_ACTIVE 2
#define COND_ELSE   4

static uint8_t cond_stack[MAX_COND_DEPTH];
static int cond_depth;

int cond_is_skipping(void)
{
    return (cond_depth > 0 && (cond_stack[cond_depth - 1] & COND_ACTIVE) == 0);
}

void cond_push(int truth)
{
    uint8_t parent_on;
    if (cond_depth >= MAX_COND_DEPTH) {
        if (pass > 1) {
            printf("%s: %d: A: Conditional nesting too deep.\n", fname, line);
            noobj = 1;
        }
        return;
    }
    parent_on = cond_is_skipping() ? 0 : COND_PARENT;
    cond_stack[cond_depth++] = (uint8_t)(parent_on | ((parent_on && truth) ? COND_ACTIVE : 0));
}

void cond_else(void)
{
    uint8_t st;
    if (cond_depth == 0) {
        if (pass > 1) {
            printf("%s: %d: A: Unexpected .else without matching .if.\n", fname, line);
            noobj = 1;
        }
        return;
    }
    st = cond_stack[cond_depth - 1];
    if (st & COND_ELSE) {
        if (pass > 1) {
            printf("%s: %d: A: Duplicate .else in conditional block.\n", fname, line);
            noobj = 1;
        }
        return;
    }
    st |= COND_ELSE;
    if (st & COND_PARENT)
        st ^= COND_ACTIVE;
    else
        st &= (uint8_t)~COND_ACTIVE;
    cond_stack[cond_depth - 1] = st;
}

void cond_endif(void)
{
    if (cond_depth == 0) {
        if (pass > 1) {
            printf("%s: %d: A: Unexpected .endif without matching .if.\n", fname, line);
            noobj = 1;
        }
        return;
    }
    cond_depth--;
}

static void cond_handle_skipped_line(const char *s)
{
    char tok[16];
    int n = 0;
    while (*s == ' ' || *s == '\t' || *s == '\r')
        s++;
    while (*s && (isalnum((unsigned char)*s) || *s == '.' || *s == '_')) {
        if (n < (int)sizeof(tok) - 1)
            tok[n++] = (char)tolower((unsigned char)*s);
        s++;
    }
    tok[n] = '\0';
    if (strcmp(tok, ".if") == 0 || strcmp(tok, "if") == 0 ||
        strcmp(tok, ".ifdef") == 0 || strcmp(tok, "ifdef") == 0 ||
        strcmp(tok, ".ifndef") == 0 || strcmp(tok, "ifndef") == 0) {
        cond_push(0);
    } else if (strcmp(tok, ".else") == 0 || strcmp(tok, "else") == 0) {
        cond_else();
    } else if (strcmp(tok, ".endif") == 0 || strcmp(tok, "endif") == 0) {
        cond_endif();
    }
}

static struct macro_def *macro_lookup(const char *name)
{
struct macro_def *m;
for (m = macro_list; m != NULL; m = m->next) {
if (strcmp(m->name, name) == 0)
return m;
}
return NULL;
}

int macro_is_defined(const char *name)
{
char buf[NCPS + 1];
memcpy(buf, name, NCPS);
buf[NCPS] = '\0';
return macro_lookup(buf) != NULL;
}

int macro_is_defined_pass(const char *name)
{
    char buf[NCPS + 1];
    struct macro_def *m;
    memcpy(buf, name, NCPS);
    buf[NCPS] = '\0';
    m = macro_lookup(buf);
    return (m != NULL && m->defpass == (uint8_t)(pass + 1));
}

static void free_macro_lines(struct macro_line *p)
{
    while (p != NULL) {
        struct macro_line *nx = p->next;
        free(p->text);
        free(p);
        p = nx;
    }
}

static void macro_clear_stack(void)
{
    while (macro_depth > 0) {
        int i;
        struct macro_frame *fr;
        macro_depth--;
        fr = &macro_stack[macro_depth];
        if (fr->is_rept) {
            free_macro_lines(fr->rept_head);
            fr->rept_head = NULL;
        }
        for (i = 0; i < fr->argc; i++)
            free(fr->argv[i]);
    }
}

static int raw_file_line(void)
{
while (fgets(ib, NINPUT, ifp) == NULL) {
if (inc_depth == 0)
return 0;
fclose(ifp);
free(fname);
inc_depth--;
ifp = inc_stack[inc_depth].fp;
fname = inc_stack[inc_depth].fname;
line = inc_stack[inc_depth].line;
}
return 1;
}

static int is_endm_line(const char *s)
{
char tok[16];
int n = 0;
while (*s == ' ' || *s == '\t' || *s == '\r')
s++;
while (*s && (isalnum((unsigned char)*s) || *s == '.' || *s == '_')) {
if (n < (int)sizeof(tok) - 1)
tok[n++] = (char)tolower((unsigned char)*s);
s++;
}
tok[n] = '\0';
if (strcmp(tok, ".endm") != 0 && strcmp(tok, "endm") != 0)
return 0;
while (*s == ' ' || *s == '\t' || *s == '\r')
s++;
return (*s == '\0' || *s == '\n' || *s == ';');
}

static int macro_find_param(struct macro_def *def, const char *pname)
{
int k;
for (k = 0; k < def->nparams; k++) {
if (strcmp(def->params[k], pname) == 0)
return k;
}
return -1;
}

static size_t macro_append(char *dst, size_t o, size_t dsz, const char *s)
{
while (*s && o + 2 < dsz)
dst[o++] = *s++;
return o;
}

static int macro_read_pname(const char *p, char *pname, int maxsz)
{
    int pn = 0;
    const char *q = p;
    while (*q && (isalnum((unsigned char)*q) || *q == '_')) {
        if (pn < maxsz - 1)
            pname[pn++] = *q;
        q++;
    }
    pname[pn] = '\0';
    return (int)(q - p);
}

static void macro_expand_line(struct macro_frame *fr, const char *src, char *dst, size_t dsz)
{
    size_t o = 0;
    const char *p = src;
    int quote = 0;
    int in_comment = 0;

    while (*p && o + 2 < dsz) {
        char ch = *p;
        if (!in_comment) {
            if (quote != 0) {
                if (ch == quote)
                    quote = 0;
            } else {
                if (ch == ';')
                    in_comment = 1;
                else if (ch == '\'' || ch == '"')
                    quote = ch;
            }
        }
        if (!in_comment && ch == '\\') {
            char nch = p[1];
            if (nch == '@') {
                char nb[16];
                snprintf(nb, sizeof(nb), "%u", fr->call_id);
                o = macro_append(dst, o, dsz, nb);
                p += 2;
                continue;
            }
            if (nch == '(' && p[2] == ')') {
                p += 3;
                continue;
            }
            if (nch == '\\') {
                dst[o++] = '\\';
                p += 2;
                continue;
            }
            if (nch == '0') {
                o = macro_append(dst, o, dsz, fr->def->name);
                p += 2;
                continue;
            }
            if (nch >= '1' && nch <= '9') {
                int idx = nch - '1';
                if (idx < fr->argc)
                    o = macro_append(dst, o, dsz, fr->argv[idx]);
                p += 2;
                continue;
            }
            if (isalpha((unsigned char)nch) || nch == '_') {
                char pname[32];
                int adv = macro_read_pname(p + 1, pname, (int)sizeof(pname));
                int k = macro_find_param(fr->def, pname);
                if (k >= 0) {
                    if (k < fr->argc)
                        o = macro_append(dst, o, dsz, fr->argv[k]);
                    p += 1 + adv;
                    continue;
                }
            }
        }
        dst[o++] = *p++;
    }
    if (o == 0 || dst[o - 1] != '\n')
        dst[o++] = '\n';
    dst[o] = '\0';
}

void macro_define(void)
{
char mname[NCPS + 1];
char id[NCPS];
int c;
struct macro_def *m = NULL;
struct macro_line **tail = NULL;
int start_line = line;

c = getnb();
if (!isalpha((unsigned char)c) && c != '_') {
fprintf(stderr, "%s: %d: A: Invalid macro name.\n", fname, line);
noobj = 1;
return;
}
getid(id, c);
memcpy(mname, id, NCPS);
mname[NCPS] = '\0';

if (pass != 0) {
    struct macro_def *em = macro_lookup(mname);
    if (em != NULL)
        em->defpass = (uint8_t)(pass + 1);
}
if (pass == 0) {
    char low[NCPS];
    int li;
    memset(low, 0, sizeof(low));
    for (li = 0; li < NCPS && mname[li] != '\0'; li++)
        low[li] = (char)tolower((unsigned char)mname[li]);
    if (lookup(low, phash, 0) != NULL)
        fprintf(stderr, "%s: %d: warning: macro '%s' shadows opcode or directive\n",
            fname, line, mname);
if (macro_lookup(mname) != NULL) {
fprintf(stderr, "%s: %d: M: Duplicate macro '%s'.\n", fname, line, mname);
noobj = 1;
} else {
m = (struct macro_def *)calloc(1, sizeof(*m));
if (!m)
oom();
strcpy(m->name, mname);
m->defpass = (uint8_t)(pass + 1);
tail = &m->lines;

/* Optional parameter list: p1, p2, ... */
for (;;) {
char pid[32];
int pn = 0;
c = getnb();
if (c == '\n' || c == ';')
break;
if (c == ',')
continue;
if (!isalpha((unsigned char)c) && c != '_') {
fprintf(stderr, "%s: %d: A: Bad macro parameter.\n", fname, line);
noobj = 1;
break;
}
pid[pn++] = (char)c;
while (*ip && (isalnum((unsigned char)*ip) || *ip == '_')) {
if (pn < (int)sizeof(pid) - 1)
pid[pn++] = *ip;
ip++;
}
pid[pn] = '\0';
if (m->nparams < MAX_MAC_ARGS)
m->params[m->nparams++] = xstrdup(pid);
}
}
}

for (;;) {
++line;
if (!raw_file_line()) {
fprintf(stderr, "%s: %d: A: Unterminated .macro '%s' (missing .endm).\n",
fname, start_line, mname);
noobj = 1;
break;
}
if (is_endm_line(ib))
break;
if (m != NULL) {
struct macro_line *ml = (struct macro_line *)malloc(sizeof(*ml));
if (!ml)
oom();
ml->text = xstrdup(ib);
ml->next = NULL;
*tail = ml;
tail = &ml->next;
}
}
if (m != NULL) {
m->next = macro_list;
macro_list = m;
}
}

static int macro_trim_len(const char *s, int n)
{
    while (n > 0) {
        char c = s[n - 1];
        if (c != ' ' && c != '\t' && c != '\r')
            break;
        n--;
    }
    return n;
}

static int macro_scan_arg(char *arg, int maxsz)
{
    int n = 0;
    int quote = 0;
    int depth = 0;

    for (;;) {
        char ch = *ip;
        int stop = 0;
        if (ch == '\0' || ch == '\n')
            break;
        if (quote != 0) {
            if (ch == quote)
                quote = 0;
        } else {
            if (ch == ';')
                stop = 1;
            else if (ch == ',' && depth == 0)
                stop = 1;
            else if (ch == '(' || ch == '[')
                depth++;
            else if ((ch == ')' || ch == ']') && depth > 0)
                depth--;
            else if (ch == '\'' || ch == '"')
                quote = ch;
        }
        if (stop)
            break;
        if (ch != '\r' && n < maxsz - 1)
            arg[n++] = ch;
        ip++;
    }
    n = macro_trim_len(arg, n);
    arg[n] = '\0';
    return n;
}

static void macro_skip_ws(void)
{
    for (;;) {
        char c = *ip;
        if (c != ' ' && c != '\t' && c != '\r')
            break;
        ip++;
    }
}

void macro_invoke(const char *id)
{
    char mname[NCPS + 1];
    struct macro_def *m;
    struct macro_frame *fr;
    char arg[NINPUT];

    memcpy(mname, id, NCPS);
    mname[NCPS] = '\0';
    m = macro_lookup(mname);
    if (m == NULL)
        return;
    if (macro_depth >= MAX_MAC_DEPTH) {
        fprintf(stderr, "%s: %d: A: Macro expansion nested too deeply ('%s').\n",
            fname, line, mname);
        noobj = 1;
        return;
    }
    fr = &macro_stack[macro_depth];
    fr->def = m;
    fr->cur = m->lines;
    fr->is_rept = 0;
    fr->rept_head = NULL;
    fr->rept_rem = 0;
    fr->argc = 0;
    fr->call_id = ++macro_call_seq;

    macro_skip_ws();
    while (*ip != '\0' && *ip != '\n' && *ip != ';') {
        macro_scan_arg(arg, (int)sizeof(arg));
        if (fr->argc < MAX_MAC_ARGS)
            fr->argv[fr->argc++] = xstrdup(arg);
        if (*ip != ',')
            break;
        ip++;
        macro_skip_ws();
    }
    macro_depth++;
}

static int rept_classify_line(const char *s)
{
    char tok[16];
    int n = 0;
    while (*s == ' ' || *s == '\t' || *s == '\r')
        s++;
    while (*s && (isalnum((unsigned char)*s) || *s == '.' || *s == '_')) {
        if (n < (int)sizeof(tok) - 1)
            tok[n++] = (char)tolower((unsigned char)*s);
        s++;
    }
    tok[n] = '\0';
    if (strcmp(tok, ".rept") == 0 || strcmp(tok, "rept") == 0)
        return 1;
    if (strcmp(tok, ".endr") == 0 || strcmp(tok, "endr") == 0)
        return -1;
    return 0;
}

static int next_input_line(void);

static int rept_read_body_line(void)
{
    if (macro_depth > 0) {
        struct macro_frame *fr = &macro_stack[macro_depth - 1];
        if (fr->cur == NULL)
            return 0;
        if (fr->is_rept) {
            strncpy(ib, fr->cur->text, NINPUT - 1);
            ib[NINPUT - 1] = '\0';
        } else {
            macro_expand_line(fr, fr->cur->text, ib, NINPUT);
        }
        fr->cur = fr->cur->next;
        return 1;
    }
    if (!raw_file_line())
        return 0;
    ++line;
    return 1;
}

void rept_define(uint32_t count)
{
    struct macro_line *head = NULL;
    struct macro_line **tail = &head;
    int depth = 1;
    int start_line = line;

    while (rept_read_body_line()) {
        int kind = rept_classify_line(ib);
        if (kind > 0)
            depth++;
        else if (kind < 0) {
            depth--;
            if (depth == 0)
                break;
        }
        if (count > 0) {
            struct macro_line *ml = (struct macro_line *)malloc(sizeof(*ml));
            if (!ml)
                oom();
            ml->text = xstrdup(ib);
            ml->next = NULL;
            *tail = ml;
            tail = &ml->next;
        }
    }
    if (depth != 0) {
        if (pass > 1) {
            printf("%s: %d: A: Unterminated .rept block (missing .endr).\n", fname, start_line);
            noobj = 1;
        }
        free_macro_lines(head);
        return;
    }
    if (count == 0 || head == NULL) {
        free_macro_lines(head);
        return;
    }
    if (macro_depth >= MAX_MAC_DEPTH) {
        if (pass > 1) {
            printf("%s: %d: A: .rept/macro nesting too deep.\n", fname, start_line);
            noobj = 1;
        }
        free_macro_lines(head);
        return;
    }
    {
        struct macro_frame *fr = &macro_stack[macro_depth++];
        fr->def = NULL;
        fr->cur = head;
        fr->rept_head = head;
        fr->rept_rem = count;
        fr->is_rept = 1;
        fr->argc = 0;
        fr->call_id = 0;
    }
}

static int next_input_line(void)
{
    while (macro_depth > 0) {
        struct macro_frame *fr = &macro_stack[macro_depth - 1];
        if (fr->cur == NULL) {
            int i;
            if (fr->is_rept && fr->rept_rem > 1) {
                fr->rept_rem--;
                fr->cur = fr->rept_head;
                continue;
            }
            macro_depth--;
            if (fr->is_rept) {
                free_macro_lines(fr->rept_head);
                fr->rept_head = NULL;
            }
            for (i = 0; i < fr->argc; i++)
                free(fr->argv[i]);
            continue;
        }
        if (fr->is_rept) {
            strncpy(ib, fr->cur->text, NINPUT - 1);
            ib[NINPUT - 1] = '\0';
        } else {
            macro_expand_line(fr, fr->cur->text, ib, NINPUT);
        }
        fr->cur = fr->cur->next;
        cur_line_is_macro = 1;
        return 1;
    }
    cur_line_is_macro = 0;
    return raw_file_line();
}

static int listbytes;

static void list_beginline(void)
{
	if (pass !=3 || !lfp)
		return;
	strcpy(lb, ib);	/* Save the input buffer */
	fprintf(lfp, "%1X %04lX : ",
		segment, (unsigned long)dot[segment]);
	listbytes = 0;
}

void list_addbyte(uint8_t byte)
{
	if (pass == 3 && lfp) {
		/* Deal with wrapping nicely (eg for .ascii) */
		if (listbytes == 8) {
			fputs(lb, lfp);
			strcpy(lb, "...\n");
			listbytes = 0;
			fprintf(lfp, "%1X %04lX : ",
				segment, (unsigned long)dot[segment]);
		}
		listbytes++;
		fprintf(lfp, "%02X ", byte);
	}
}

void list_endline(void)
{
	if (pass == 3 && lfp) {
		while(listbytes++ < 8)
			fputs("   ", lfp);
		fputs(lb, lfp);
	}
}

int main(int argc, char *argv[])
{
	char *ifn;
	char *ofn = NULL;
	char *p, *e;

	int opt;

	/* Lots of options need adding yet */
	while ((opt = getopt(argc, argv, "I:o:l:")) != -1) {
		switch (opt) {
		case 'I':
			add_inc_dir(optarg);
			break;
		case 'o':
			ofn = optarg;
			break;
		case 'l':
			listname = optarg;
			break;
		default:
			usage();
			break;
		}
	}
	if (optind != argc - 1)
		usage();
	ifn = argv[optind];

	if ((ifp=fopen(ifn, "r")) == NULL) {
		fprintf(stderr, "%s: cannot open\n", ifn);
		exit(BAD);
	}

	if (ofn == NULL) {
		ofn = xstrdup(ifn);
		p = strrchr(ofn, '.');
		if (p == NULL || p[1] == 0) {
			fprintf(stderr, "%s: expected extensions.\n", ifn);
			exit(BAD);
		}
		p[1] = 'o';
		p[2] = '\0';
	}

	if ((ofp=fopen(ofn, "w")) == NULL) {
		fprintf(stderr, "%s: cannot create.\n", ofn);
		exit(BAD);
	}
	if (listname) {
		lfp = fopen(listname, "w");
		if (lfp == NULL) {
			fprintf(stderr, "%s: cannot create.\n", listname);
			exit(BAD);
		}
	}

	syminit();
	fname = xstrdup(ifn);
	for (pass=0; pass<4; ++pass) {
		if (outpass() == 0)
			continue;
		line = 1;
		local_scope_id = 0;
		memset(num_def_count, 0, sizeof(num_def_count));
		macro_call_seq = 0;
		macro_clear_stack();
		cond_depth = 0;
		memset(dot, 0, sizeof(dot));
		fseek(ifp, 0L, 0);
		while (next_input_line()) {
			/* Pre-processor output */
			if (*ib == '#' && ib[1] == ' ') {
				free(fname);
				line = strtoul(ib +2, &p, 10);
				p++;
				e = strrchr(p , '"');
				if (e)
					*e = 0;
				fname = xstrdup(p);
			/* Normal assembly */
			} else {
				list_beginline();
				ep = &eb[0];
				ip = &ib[0];
				if (setjmp(env) == 0) {
					if (cond_is_skipping())
						cond_handle_skipped_line(ib);
					else
						asmline();
				}
				list_endline();
				if (!cur_line_is_macro)
					++line;
			}
		}
		if (cond_depth > 0 && pass > 1) {
			printf("%s: %d: A: Unterminated .if block (missing .endif).\n", fname, line);
			noobj = 1;
		}
		/* Don't continue once we know we failed */
		if (noobj)
			break;
	}
	if (!noobj) {
		pass = 3;
		outeof();
	} else {
		if (unlink(ofn))
			perror(ofn);
	}
	/* Return an error code if no object was created */
	exit(noobj);
}

