#include "awk.h"
#include <string.h>

static const char *g_src = "";
static size_t      g_pos = 0;
static size_t      g_tok_start = 0;
static int         g_line = 1;

void awk_lex_init(const char *src)
{
    g_src = src ? src : "";
    g_pos = 0;
    g_tok_start = 0;
    g_line = 1;
}

int awk_lex_line(void)
{
    return g_line;
}

static int is_ident_start(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int is_ident_ch(char c)
{
    return is_ident_start(c) || (c >= '0' && c <= '9');
}

static int hex_val(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static char decode_escape(void)
{
    char c = g_src[g_pos];
    if (!c)
        return '\\';
    g_pos++;
    switch (c) {
    case 'n':  return '\n';
    case 't':  return '\t';
    case 'r':  return '\r';
    case 'f':  return '\f';
    case 'b':  return '\b';
    case 'a':  return '\a';
    case 'v':  return '\v';
    case '\\': return '\\';
    case '"':  return '"';
    case '/':  return '/';
    case 'x': {
        int h1 = hex_val(g_src[g_pos]);
        if (h1 >= 0) {
            int val = h1;
            int h2;
            g_pos++;
            h2 = hex_val(g_src[g_pos]);
            if (h2 >= 0) {
                val = (val << 4) | h2;
                g_pos++;
            }
            return (char)val;
        }
        return 'x';
    }
    default:
        if (c >= '0' && c <= '7') {
            int val = c - '0';
            int k;
            for (k = 0; k < 2 && g_src[g_pos] >= '0' && g_src[g_pos] <= '7'; k++) {
                val = (val << 3) | (g_src[g_pos] - '0');
                g_pos++;
            }
            return (char)val;
        }
        return c;
    }
}

static awk_tok_t kw_lookup(const char *s)
{
    if (strcmp(s, "BEGIN") == 0)    return TOK_BEGIN;
    if (strcmp(s, "END") == 0)      return TOK_END;
    if (strcmp(s, "if") == 0)       return TOK_IF;
    if (strcmp(s, "else") == 0)     return TOK_ELSE;
    if (strcmp(s, "while") == 0)    return TOK_WHILE;
    if (strcmp(s, "do") == 0)       return TOK_DO;
    if (strcmp(s, "for") == 0)      return TOK_FOR;
    if (strcmp(s, "in") == 0)       return TOK_IN;
    if (strcmp(s, "break") == 0)    return TOK_BREAK;
    if (strcmp(s, "continue") == 0) return TOK_CONTINUE;
    if (strcmp(s, "next") == 0)     return TOK_NEXT;
    if (strcmp(s, "exit") == 0)     return TOK_EXIT;
    if (strcmp(s, "delete") == 0)   return TOK_DELETE;
    if (strcmp(s, "return") == 0)   return TOK_RETURN;
    if (strcmp(s, "function") == 0) return TOK_FUNCTION;
    if (strcmp(s, "print") == 0)    return TOK_PRINT;
    if (strcmp(s, "printf") == 0)   return TOK_PRINTF;
    if (strcmp(s, "getline") == 0)  return TOK_GETLINE;
    return TOK_IDENT;
}

void awk_lex_next(awk_token_t *out)
{
    char c;

    out->len = 0;
    out->text[0] = '\0';
    out->num = AWK_I32_TO_N(0);

    for (;;) {
        c = g_src[g_pos];
        if (c == ' ' || c == '\t' || c == '\r') {
            g_pos++;
            continue;
        }
        if (c == '\\' && g_src[g_pos + 1] == '\n') {
            g_pos += 2;
            g_line++;
            continue;
        }
        if (c == '\\' && g_src[g_pos + 1] == '\r' && g_src[g_pos + 2] == '\n') {
            g_pos += 3;
            g_line++;
            continue;
        }
        if (c == '#') {
            while (g_src[g_pos] && g_src[g_pos] != '\n')
                g_pos++;
            continue;
        }
        break;
    }

    g_tok_start = g_pos;
    out->line = g_line;
    c = g_src[g_pos];

    if (c == '\0') {
        out->kind = TOK_EOF;
        return;
    }
    if (c == '\n') {
        g_pos++;
        g_line++;
        out->kind = TOK_NL;
        return;
    }
    if (c == ';') { g_pos++; out->kind = TOK_SEMI; return; }

    /* Number literal */
    if ((c >= '0' && c <= '9') || (c == '.' && g_src[g_pos + 1] >= '0' && g_src[g_pos + 1] <= '9')) {
        size_t n = 0;
        while (g_src[g_pos] >= '0' && g_src[g_pos] <= '9') {
            if (n + 1 < sizeof(out->text)) out->text[n++] = g_src[g_pos];
            g_pos++;
        }
        if (g_src[g_pos] == '.') {
            if (n + 1 < sizeof(out->text)) out->text[n++] = g_src[g_pos];
            g_pos++;
            while (g_src[g_pos] >= '0' && g_src[g_pos] <= '9') {
                if (n + 1 < sizeof(out->text)) out->text[n++] = g_src[g_pos];
                g_pos++;
            }
        }
        if (g_src[g_pos] == 'e' || g_src[g_pos] == 'E') {
            size_t save = g_pos;
            size_t sn = n;
            if (n + 1 < sizeof(out->text)) out->text[n++] = g_src[g_pos];
            g_pos++;
            if (g_src[g_pos] == '+' || g_src[g_pos] == '-') {
                if (n + 1 < sizeof(out->text)) out->text[n++] = g_src[g_pos];
                g_pos++;
            }
            if (g_src[g_pos] >= '0' && g_src[g_pos] <= '9') {
                while (g_src[g_pos] >= '0' && g_src[g_pos] <= '9') {
                    if (n + 1 < sizeof(out->text)) out->text[n++] = g_src[g_pos];
                    g_pos++;
                }
            } else {
                g_pos = save;
                n = sn;
            }
        }
        out->text[n] = '\0';
        out->len = n;
        out->num = awk_str_to_num(out->text);
        out->kind = TOK_NUM;
        return;
    }

    /* String literal */
    if (c == '"') {
        size_t n = 0;
        g_pos++;
        while (g_src[g_pos] && g_src[g_pos] != '"') {
            char ch = g_src[g_pos++];
            if (ch == '\n')
                awk_die("unterminated string literal");
            if (ch == '\\')
                ch = decode_escape();
            if (n + 1 < sizeof(out->text))
                out->text[n++] = ch;
        }
        if (g_src[g_pos] != '"')
            awk_die("unterminated string literal");
        g_pos++;
        out->text[n] = '\0';
        out->len = n;
        out->kind = TOK_STR;
        return;
    }

    /* Identifier / keyword */
    if (is_ident_start(c)) {
        size_t n = 0;
        while (is_ident_ch(g_src[g_pos])) {
            if (n + 1 < sizeof(out->text))
                out->text[n++] = g_src[g_pos];
            g_pos++;
        }
        out->text[n] = '\0';
        out->len = n;
        out->kind = kw_lookup(out->text);
        return;
    }

    /* Multi-char and single-char operators */
    g_pos++;
    switch (c) {
    case '(': out->kind = TOK_LPAREN; return;
    case ')': out->kind = TOK_RPAREN; return;
    case '{': out->kind = TOK_LBRACE; return;
    case '}': out->kind = TOK_RBRACE; return;
    case '[': out->kind = TOK_LBRACK; return;
    case ']': out->kind = TOK_RBRACK; return;
    case ',': out->kind = TOK_COMMA;  return;
    case '$': out->kind = TOK_DOLLAR; return;
    case '?': out->kind = TOK_QUEST;  return;
    case ':': out->kind = TOK_COLON;  return;
    case '~': out->kind = TOK_TILDE;  return;
    case '|':
        if (g_src[g_pos] == '|') { g_pos++; out->kind = TOK_OR; return; }
        out->kind = TOK_PIPE; return;
    case '&':
        if (g_src[g_pos] == '&') { g_pos++; out->kind = TOK_AND; return; }
        awk_die("unexpected '&'");
        return;
    case '=':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_EQ; return; }
        out->kind = TOK_ASSIGN; return;
    case '!':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_NE; return; }
        if (g_src[g_pos] == '~') { g_pos++; out->kind = TOK_NTILDE; return; }
        out->kind = TOK_BANG; return;
    case '<':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_LE; return; }
        out->kind = TOK_LT; return;
    case '>':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_GE; return; }
        if (g_src[g_pos] == '>') { g_pos++; out->kind = TOK_APPEND; return; }
        out->kind = TOK_GT; return;
    case '+':
        if (g_src[g_pos] == '+') { g_pos++; out->kind = TOK_INC; return; }
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_ADD_EQ; return; }
        out->kind = TOK_PLUS; return;
    case '-':
        if (g_src[g_pos] == '-') { g_pos++; out->kind = TOK_DEC; return; }
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_SUB_EQ; return; }
        out->kind = TOK_MINUS; return;
    case '*':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_MUL_EQ; return; }
        if (g_src[g_pos] == '*') {
            g_pos++;
            if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_POW_EQ; return; }
            out->kind = TOK_CARET; return;
        }
        out->kind = TOK_STAR; return;
    case '/':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_DIV_EQ; return; }
        out->kind = TOK_SLASH; return;
    case '%':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_MOD_EQ; return; }
        out->kind = TOK_PERCENT; return;
    case '^':
        if (g_src[g_pos] == '=') { g_pos++; out->kind = TOK_POW_EQ; return; }
        out->kind = TOK_CARET; return;
    default:
        awk_die("unexpected character in program");
    }
}

/* Re-scan a TOK_SLASH or TOK_DIV_EQ as a /regex/ literal from g_tok_start. */
void awk_lex_rescan_regex(awk_token_t *tok)
{
    size_t n = 0;
    int in_class = 0;

    g_pos = g_tok_start + 1; /* skip opening '/' */
    while (g_src[g_pos]) {
        char c = g_src[g_pos++];
        if (c == '\n')
            awk_die("unterminated regex literal");
        if (c == '\\' && g_src[g_pos]) {
            char e = g_src[g_pos++];
            if (e == '/') {
                if (n + 1 < sizeof(tok->text)) tok->text[n++] = '/';
            } else if (e == 'n') {
                if (n + 1 < sizeof(tok->text)) tok->text[n++] = '\n';
            } else if (e == 't') {
                if (n + 1 < sizeof(tok->text)) tok->text[n++] = '\t';
            } else {
                if (n + 2 < sizeof(tok->text)) {
                    tok->text[n++] = '\\';
                    tok->text[n++] = e;
                }
            }
            continue;
        }
        if (c == '[' && !in_class) {
            in_class = 1;
        } else if (c == ']' && in_class) {
            in_class = 0;
        } else if (c == '/' && !in_class) {
            tok->text[n] = '\0';
            tok->len = n;
            tok->kind = TOK_REGEX;
            return;
        }
        if (n + 1 < sizeof(tok->text))
            tok->text[n++] = c;
    }
    awk_die("unterminated regex literal");
}
