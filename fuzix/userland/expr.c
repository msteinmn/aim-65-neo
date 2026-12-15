/* Compact POSIX-style expr for AIM-65 NEO FUZIX */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    int is_num;
    long num;
    char str[128];
} Val;

static char **av;
static int ac, pos;

static int parse_int(const char *s, long *out)
{
    char *end = NULL;
    if (!s || !*s)
        return 0;
    if (*s != '-' && *s != '+' && !isdigit((unsigned char)*s))
        return 0;
    *out = strtol(s, &end, 10);
    return (end && *end == '\0');
}

static Val mk_num(long n)
{
    Val v;
    v.is_num = 1;
    v.num = n;
    snprintf(v.str, sizeof(v.str), "%ld", n);
    return v;
}

static Val mk_str(const char *s)
{
    Val v;
    long n = 0;
    v.is_num = parse_int(s, &n);
    v.num = n;
    strncpy(v.str, s, sizeof(v.str) - 1);
    v.str[sizeof(v.str) - 1] = '\0';
    return v;
}

static int is_truthy(const Val *v)
{
    if (v->is_num)
        return v->num != 0;
    return v->str[0] != '\0';
}

static int match_tok(const char *tok)
{
    if (pos < ac && strcmp(av[pos], tok) == 0) {
        pos++;
        return 1;
    }
    return 0;
}

static Val expr_or(void);

static Val expr_atom(void)
{
    if (match_tok("(")) {
        Val v = expr_or();
        if (!match_tok(")")) {
            fprintf(stderr, "expr: syntax error\n");
            exit(2);
        }
        return v;
    }
    if (match_tok("length") && pos < ac)
        return mk_num((long)strlen(av[pos++]));
    if (match_tok("substr") && pos + 2 < ac) {
        const char *s = av[pos++];
        long idx = atol(av[pos++]);
        long len = atol(av[pos++]);
        long slen = (long)strlen(s);
        char buf[128];
        if (idx < 1 || len <= 0 || idx > slen)
            return mk_str("");
        if (idx - 1 + len > slen)
            len = slen - (idx - 1);
        if (len >= (long)sizeof(buf))
            len = (long)sizeof(buf) - 1;
        memcpy(buf, s + idx - 1, (size_t)len);
        buf[len] = '\0';
        return mk_str(buf);
    }
    if (pos >= ac) {
        fprintf(stderr, "expr: syntax error\n");
        exit(2);
    }
    return mk_str(av[pos++]);
}

static Val expr_mul(void)
{
    Val l = expr_atom();
    while (pos < ac) {
        const char *op = av[pos];
        if (strcmp(op, "*") && strcmp(op, "/") && strcmp(op, "%"))
            break;
        pos++;
        Val r = expr_atom();
        if (!l.is_num || !r.is_num) {
            fprintf(stderr, "expr: non-integer argument\n");
            exit(2);
        }
        if ((op[0] == '/' || op[0] == '%') && r.num == 0) {
            fprintf(stderr, "expr: division by zero\n");
            exit(2);
        }
        if (op[0] == '*') l = mk_num(l.num * r.num);
        else if (op[0] == '/') l = mk_num(l.num / r.num);
        else l = mk_num(l.num % r.num);
    }
    return l;
}

static Val expr_add(void)
{
    Val l = expr_mul();
    while (pos < ac && (strcmp(av[pos], "+") == 0 || strcmp(av[pos], "-") == 0)) {
        char op = av[pos++][0];
        Val r = expr_mul();
        if (!l.is_num || !r.is_num) {
            fprintf(stderr, "expr: non-integer argument\n");
            exit(2);
        }
        l = mk_num(op == '+' ? (l.num + r.num) : (l.num - r.num));
    }
    return l;
}

static Val expr_cmp(void)
{
    Val l = expr_add();
    while (pos < ac) {
        const char *op = av[pos];
        int cmp, res = 0;
        if (strcmp(op, "=") && strcmp(op, "!=") && strcmp(op, "<") &&
            strcmp(op, "<=") && strcmp(op, ">") && strcmp(op, ">="))
            break;
        pos++;
        Val r = expr_add();
        if (l.is_num && r.is_num)
            cmp = (l.num < r.num) ? -1 : (l.num > r.num ? 1 : 0);
        else
            cmp = strcmp(l.str, r.str);
        if (strcmp(op, "=") == 0) res = (cmp == 0);
        else if (strcmp(op, "!=") == 0) res = (cmp != 0);
        else if (strcmp(op, "<") == 0) res = (cmp < 0);
        else if (strcmp(op, "<=") == 0) res = (cmp <= 0);
        else if (strcmp(op, ">") == 0) res = (cmp > 0);
        else if (strcmp(op, ">=") == 0) res = (cmp >= 0);
        l = mk_num(res);
    }
    return l;
}

static Val expr_and(void)
{
    Val l = expr_cmp();
    while (match_tok("&")) {
        Val r = expr_cmp();
        l = (is_truthy(&l) && is_truthy(&r)) ? l : mk_num(0);
    }
    return l;
}

static Val expr_or(void)
{
    Val l = expr_and();
    while (match_tok("|")) {
        Val r = expr_and();
        l = is_truthy(&l) ? l : r;
    }
    return l;
}

int main(int argc, char **argv)
{
    Val res;
    if (argc < 2) {
        fprintf(stderr, "usage: expr expression\n");
        return 2;
    }
    ac = argc;
    av = argv;
    pos = 1;
    res = expr_or();
    if (pos < ac) {
        fprintf(stderr, "expr: syntax error\n");
        return 2;
    }
    printf("%s\n", res.str);
    return is_truthy(&res) ? 0 : 1;
}
