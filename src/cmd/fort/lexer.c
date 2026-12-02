#include "forneo.h"
#include <ctype.h>
#include <string.h>

static int is_blank_line(const char *s) {
    while (*s) {
        if (*s != ' ' && *s != '\t' && *s != '\r' && *s != '\n') {
            return 0;
        }
        s++;
    }
    return 1;
}

static int is_comment_line(const char *s) {
    if (s[0] == 'C' || s[0] == 'c' || s[0] == '*' || s[0] == '!') {
        return 1;
    }
    while (*s == ' ' || *s == '\t') {
        s++;
    }
    return (*s == '!');
}

static void strip_eol(char *s) {
    size_t n = strlen(s);
    while (n > 0 && (s[n - 1] == '\n' || s[n - 1] == '\r')) {
        s[--n] = '\0';
    }
}

/* Strip inline '!' comments outside single-quoted string literals */
static void strip_inline_comment(char *s) {
    int in_str = 0;
    for (; *s; s++) {
        if (*s == '\'') {
            if (in_str && s[1] == '\'') {
                s++;
            } else {
                in_str = !in_str;
            }
        } else if (!in_str && *s == '!') {
            *s = '\0';
            return;
        }
    }
}

/* Detect classic fixed-form format (cols 1-5 digits/spaces, col 6 space/cont, no tabs in cols 1-6)
 * and truncate card sequence columns 73..80 if applicable. */
static void normalize_fixed_columns(char *raw) {
    int i;
    size_t len = strlen(raw);
    if (len <= 72) {
        return;
    }
    for (i = 0; i < 6; i++) {
        char c = raw[i];
        if (c == '\t') {
            return; /* Free-form / tab-indented line: do not clip col 73 */
        }
        if (i < 5 && c != ' ' && !isdigit((unsigned char)c)) {
            return; /* Free-form code starting in cols 1-5: do not clip */
        }
    }
    raw[72] = '\0';
}

/* Classic fixed-form continuation: cols 1-5 spaces, col 6 non-blank and != '0' */
static int is_fixed_continuation(const char *raw) {
    int i;
    if (strlen(raw) < 6) {
        return 0;
    }
    for (i = 0; i < 5; i++) {
        if (raw[i] != ' ') {
            return 0;
        }
    }
    return (raw[5] != ' ' && raw[5] != '\t' && raw[5] != '0');
}

/* If a line uses classic fixed-form columns 1-6, blank out column 6 ('0' means no continuation)
 * and insert a space between cols 1-5 label and col 7 statement so `10000CONTINUE` tokenizes cleanly. */
static void prepare_initial_line(char *raw, char *out_buf, size_t out_sz) {
    int fixed_hdr = 1;
    int i;
    size_t len = strlen(raw);

    if (len >= 7) {
        for (i = 0; i < 5; i++) {
            if (raw[i] != ' ' && !isdigit((unsigned char)raw[i])) {
                fixed_hdr = 0;
                break;
            }
        }
        if (fixed_hdr && (raw[5] == ' ' || raw[5] == '0')) {
            /* Copy cols 1-5, force space at col 6, then copy col 7+ */
            size_t rest = len - 6;
            if (6 + rest >= out_sz) {
                rest = out_sz - 7;
            }
            memcpy(out_buf, raw, 5);
            out_buf[5] = ' ';
            memcpy(out_buf + 6, raw + 6, rest);
            out_buf[6 + rest] = '\0';
            return;
        }
    }
    strncpy(out_buf, raw, out_sz - 1);
    out_buf[out_sz - 1] = '\0';
}

/* Trailing '&' free-form continuation outside string literals */
static int has_trailing_amp(char *s) {
    int in_str = 0;
    char *last_amp = NULL;
    char *p;
    for (p = s; *p; p++) {
        if (*p == '\'') {
            if (in_str && p[1] == '\'') {
                p++;
            } else {
                in_str = !in_str;
            }
        } else if (!in_str) {
            if (*p == '&') {
                last_amp = p;
            } else if (*p != ' ' && *p != '\t') {
                last_amp = NULL;
            }
        }
    }
    if (last_amp) {
        *last_amp = '\0';
        return 1;
    }
    return 0;
}

static int read_raw_line(CompilerState *cs, Lexer *lx, char *out, size_t out_sz, uint16_t *line_no) {
    int ch;
    if (lx->has_pushback) {
        strncpy(out, lx->pushback_line, out_sz - 1);
        out[out_sz - 1] = '\0';
        *line_no = lx->pushback_num;
        lx->has_pushback = 0;
        return 1;
    }
    if (lx->eof_reached || !fgets(out, (int)out_sz, lx->fp)) {
        lx->eof_reached = 1;
        return 0;
    }
    lx->phys_line++;
    *line_no = lx->phys_line;

    /* Detect overlong physical lines cleanly instead of splitting mid-token */
    if (strchr(out, '\n') == NULL && !feof(lx->fp)) {
        while ((ch = fgetc(lx->fp)) != EOF && ch != '\n') {
            /* drain rest of overlong physical line */
        }
        fn_error(cs, DIAG_LIMIT, lx->phys_line,
                 "Physical source line exceeds %u chars", (unsigned)(out_sz - 2));
        return -1;
    }
    strip_eol(out);
    return 1;
}

static void pushback_raw_line(Lexer *lx, const char *line, uint16_t line_no) {
    strncpy(lx->pushback_line, line, FN_RAW_LINE_SZ - 1);
    lx->pushback_line[FN_RAW_LINE_SZ - 1] = '\0';
    lx->pushback_num = line_no;
    lx->has_pushback = 1;
}

void lex_init(Lexer *lx, FILE *fp, const char *filename) {
    memset(lx, 0, sizeof(*lx));
    lx->fp = fp;
    lx->filename = filename;
}

static Token *emit_tok(CompilerState *cs, TokenKind kind, uint16_t line) {
    Token *t;
    if (cs->tok_count >= FN_STMT_TOKENS) {
        fn_error(cs, DIAG_LIMIT, line, "Statement exceeds %u tokens", FN_STMT_TOKENS);
        return NULL;
    }
    t = &cs->toks[cs->tok_count++];
    t->kind = kind;
    t->line = line;
    t->ival = 0;
    t->str_off = 0;
    return t;
}

static TokenKind lookup_keyword(const char *up) {
    switch (up[0]) {
    case 'B':
        if (strcmp(up, "BACKSPACE") == 0) return KW_BACKSPACE;
        if (strcmp(up, "BLOCK") == 0) return KW_BLOCK;
        if (strcmp(up, "BLOCKDATA") == 0) return KW_BLOCK;
        break;
    case 'C':
        if (strcmp(up, "CALL") == 0) return KW_CALL;
        if (strcmp(up, "CHARACTER") == 0) return KW_CHARACTER;
        if (strcmp(up, "CLOSE") == 0) return KW_CLOSE;
        if (strcmp(up, "COMMON") == 0) return KW_COMMON;
        if (strcmp(up, "COMPLEX") == 0) return KW_COMPLEX;
        if (strcmp(up, "CONTINUE") == 0) return KW_CONTINUE;
        break;
    case 'D':
        if (strcmp(up, "DATA") == 0) return KW_DATA;
        if (strcmp(up, "DIMENSION") == 0) return KW_DIMENSION;
        if (strcmp(up, "DO") == 0) return KW_DO;
        if (strcmp(up, "DOUBLE") == 0) return KW_DOUBLE;
        break;
    case 'E':
        if (strcmp(up, "ELSE") == 0) return KW_ELSE;
        if (strcmp(up, "ELSEIF") == 0) return KW_ELSEIF;
        if (strcmp(up, "END") == 0) return KW_END;
        if (strcmp(up, "ENDDO") == 0) return KW_ENDDO;
        if (strcmp(up, "ENDFILE") == 0) return KW_ENDFILE;
        if (strcmp(up, "ENDIF") == 0) return KW_ENDIF;
        if (strcmp(up, "EQUIVALENCE") == 0) return KW_EQUIVALENCE;
        if (strcmp(up, "EXTERNAL") == 0) return KW_EXTERNAL;
        break;
    case 'F':
        if (strcmp(up, "FORMAT") == 0) return KW_FORMAT;
        if (strcmp(up, "FUNCTION") == 0) return KW_FUNCTION;
        break;
    case 'G':
        if (strcmp(up, "GOTO") == 0) return KW_GOTO;
        break;
    case 'I':
        if (strcmp(up, "IF") == 0) return KW_IF;
        if (strcmp(up, "IMPLICIT") == 0) return KW_IMPLICIT;
        if (strcmp(up, "INQUIRE") == 0) return KW_INQUIRE;
        if (strcmp(up, "INTEGER") == 0) return KW_INTEGER;
        if (strcmp(up, "INTRINSIC") == 0) return KW_INTRINSIC;
        break;
    case 'L':
        if (strcmp(up, "LOGICAL") == 0) return KW_LOGICAL;
        break;
    case 'O':
        if (strcmp(up, "OPEN") == 0) return KW_OPEN;
        break;
    case 'P':
        if (strcmp(up, "PARAMETER") == 0) return KW_PARAMETER;
        if (strcmp(up, "PRECISION") == 0) return KW_PRECISION;
        if (strcmp(up, "PRINT") == 0) return KW_PRINT;
        if (strcmp(up, "PROGRAM") == 0) return KW_PROGRAM;
        break;
    case 'R':
        if (strcmp(up, "READ") == 0) return KW_READ;
        if (strcmp(up, "REAL") == 0) return KW_REAL;
        if (strcmp(up, "RETURN") == 0) return KW_RETURN;
        if (strcmp(up, "REWIND") == 0) return KW_REWIND;
        break;
    case 'S':
        if (strcmp(up, "SAVE") == 0) return KW_SAVE;
        if (strcmp(up, "STOP") == 0) return KW_STOP;
        if (strcmp(up, "SUBROUTINE") == 0) return KW_SUBROUTINE;
        break;
    case 'T':
        if (strcmp(up, "THEN") == 0) return KW_THEN;
        break;
    case 'W':
        if (strcmp(up, "WRITE") == 0) return KW_WRITE;
        break;
    default:
        break;
    }
    return TOK_IDENT;
}

/* Match a second keyword word separated by spaces (e.g. GO TO, END IF, ELSE IF, DOUBLE PRECISION) */
static int match_second_word(const char **pp, const char *target_upper) {
    const char *sp = *pp;
    size_t tlen = strlen(target_upper);
    size_t i;
    while (*sp == ' ' || *sp == '\t') {
        sp++;
    }
    for (i = 0; i < tlen; i++) {
        if ((char)toupper((unsigned char)sp[i]) != target_upper[i]) {
            return 0;
        }
    }
    if (isalnum((unsigned char)sp[tlen]) || sp[tlen] == '_') {
        return 0;
    }
    *pp = sp + tlen;
    return 1;
}

static int tokenize_statement(CompilerState *cs, Lexer *lx, const char *buf, uint16_t line) {
    const char *p = buf;
    cs->tok_count = 0;
    cs->tok_pos = 0;

    while (*p == ' ' || *p == '\t') {
        p++;
    }

    /* Optional leading statement label (1..99999) */
    if (isdigit((unsigned char)*p)) {
        uint32_t lbl = 0;
        const char *q = p;
        while (isdigit((unsigned char)*q)) {
            lbl = lbl * 10u + (uint32_t)(*q - '0');
            if (lbl > 99999u) {
                fn_error(cs, DIAG_SYNTAX, line, "Statement label out of range (1..99999)");
                return 0;
            }
            q++;
        }
        if (*q == ' ' || *q == '\t') {
            Token *t;
            if (lbl == 0) {
                fn_error(cs, DIAG_SYNTAX, line, "Statement label 0 is invalid");
                return 0;
            }
            t = emit_tok(cs, TOK_LABEL_DEF, line);
            if (!t) return 0;
            t->ival = (int32_t)lbl;
            p = q;
        }
    }

    while (*p) {
        Token *t;
        if (*p == ' ' || *p == '\t') {
            p++;
            continue;
        }

        /* Dotted operator or logical constant (.EQ., .NEQV., .TRUE., etc.) */
        if (*p == '.') {
            char dotbuf[8];
            int k = 0;
            const char *q = p + 1;
            while (isalpha((unsigned char)*q) && k < 7) {
                dotbuf[k++] = (char)toupper((unsigned char)*q++);
            }
            dotbuf[k] = '\0';
            if (*q == '.') {
                TokenKind dk = TOK_EOF;
                if (strcmp(dotbuf, "EQ") == 0) dk = TOK_EQ;
                else if (strcmp(dotbuf, "NE") == 0) dk = TOK_NE;
                else if (strcmp(dotbuf, "LT") == 0) dk = TOK_LT;
                else if (strcmp(dotbuf, "LE") == 0) dk = TOK_LE;
                else if (strcmp(dotbuf, "GT") == 0) dk = TOK_GT;
                else if (strcmp(dotbuf, "GE") == 0) dk = TOK_GE;
                else if (strcmp(dotbuf, "AND") == 0) dk = TOK_AND;
                else if (strcmp(dotbuf, "OR") == 0) dk = TOK_OR;
                else if (strcmp(dotbuf, "NOT") == 0) dk = TOK_NOT;
                else if (strcmp(dotbuf, "EQV") == 0) dk = TOK_EQV;
                else if (strcmp(dotbuf, "NEQV") == 0) dk = TOK_NEQV;
                else if (strcmp(dotbuf, "TRUE") == 0) dk = TOK_TRUE;
                else if (strcmp(dotbuf, "FALSE") == 0) dk = TOK_FALSE;

                if (dk != TOK_EOF) {
                    if (!emit_tok(cs, dk, line)) return 0;
                    p = q + 1;
                    continue;
                }
            }
            fn_error(cs, DIAG_SYNTAX, line, "Invalid dotted operator near '%s'", p);
            return 0;
        }

        /* Single-quoted string literal (with '' escape) using static lx->tok_scratch */
        if (*p == '\'') {
            uint16_t slen = 0;
            p++;
            while (*p) {
                if (*p == '\'') {
                    if (p[1] == '\'') {
                        if (slen >= FN_TOK_SCRATCH_SZ - 1) {
                            fn_error(cs, DIAG_LIMIT, line, "String literal exceeds %u chars", FN_TOK_SCRATCH_SZ - 1);
                            return 0;
                        }
                        lx->tok_scratch[slen++] = '\'';
                        p += 2;
                        continue;
                    }
                    break;
                }
                if (slen >= FN_TOK_SCRATCH_SZ - 1) {
                    fn_error(cs, DIAG_LIMIT, line, "String literal exceeds %u chars", FN_TOK_SCRATCH_SZ - 1);
                    return 0;
                }
                lx->tok_scratch[slen++] = *p++;
            }
            if (*p != '\'') {
                fn_error(cs, DIAG_SYNTAX, line, "Unterminated string literal");
                return 0;
            }
            p++;
            lx->tok_scratch[slen] = '\0';
            t = emit_tok(cs, TOK_STRING, line);
            if (!t) return 0;
            t->str_off = fn_pool_add(cs, lx->tok_scratch, slen);
            if (cs->diag_kind != DIAG_NONE) return 0;
            continue;
        }

        /* Identifier or keyword */
        if (isalpha((unsigned char)*p)) {
            char idbuf[24];
            uint16_t n = 0;
            TokenKind kw;
            while (isalnum((unsigned char)*p) || *p == '_') {
                if (*p == '_') {
                    fn_error(cs, DIAG_UNSUPPORTED, line, "Underscore in identifier is non-F77");
                    return 0;
                }
                if (n < sizeof(idbuf) - 1) {
                    idbuf[n++] = (char)toupper((unsigned char)*p);
                }
                p++;
            }
            idbuf[n] = '\0';
            kw = lookup_keyword(idbuf);

            /* Classic F77 two-word keyword forms */
            if (kw == TOK_IDENT && strcmp(idbuf, "GO") == 0) {
                if (match_second_word(&p, "TO")) {
                    kw = KW_GOTO;
                }
            } else if (kw == KW_END) {
                if (match_second_word(&p, "IF")) kw = KW_ENDIF;
                else if (match_second_word(&p, "DO")) kw = KW_ENDDO;
            } else if (kw == KW_ELSE) {
                if (match_second_word(&p, "IF")) kw = KW_ELSEIF;
            } else if (kw == KW_DOUBLE) {
                (void)match_second_word(&p, "PRECISION");
            }

            t = emit_tok(cs, kw, line);
            if (!t) return 0;
            if (kw == KW_FORMAT) {
                const char *fstart;
                int depth = 0;
                int in_q = 0;
                Token *ft;
                while (*p == ' ' || *p == '\t') p++;
                if (*p != '(') {
                    fn_error(cs, DIAG_SYNTAX, line, "Expected '(' after FORMAT");
                    return 0;
                }
                fstart = p;
                while (*p) {
                    if (in_q) {
                        if (*p == '\'') {
                            if (p[1] == '\'') { p += 2; continue; }
                            in_q = 0;
                        }
                        p++;
                        continue;
                    }
                    if (*p == '\'') {
                        in_q = 1;
                        p++;
                        continue;
                    }
                    if (isdigit((unsigned char)*p) && (p == fstart || !isalpha((unsigned char)p[-1]))) {
                        const char *digs = p;
                        int hlen = 0;
                        while (isdigit((unsigned char)*digs) && hlen < 1000) {
                            hlen = hlen * 10 + (*digs - '0');
                            digs++;
                        }
                        if ((*digs == 'H' || *digs == 'h') && hlen > 0) {
                            p = digs + 1;
                            while (*p && hlen > 0) { p++; hlen--; }
                            continue;
                        }
                    }
                    if (*p == '(') {
                        depth++;
                    } else if (*p == ')') {
                        depth--;
                        if (depth == 0) {
                            p++;
                            break;
                        }
                    }
                    p++;
                }
                if (depth != 0) {
                    fn_error(cs, DIAG_SYNTAX, line, "Unclosed '(' in FORMAT statement");
                    return 0;
                }
                ft = emit_tok(cs, TOK_STRING, line);
                if (!ft) return 0;
                ft->str_off = fn_pool_add(cs, fstart, (uint16_t)(p - fstart));
                if (cs->diag_kind != DIAG_NONE) return 0;
                continue;
            }
            if (kw == TOK_IDENT) {
                if (n > 6) {
                    fn_error(cs, DIAG_UNSUPPORTED, line,
                             "Identifier '%s' exceeds 6-char ANSI F77 limit", idbuf);
                    return 0;
                }
                t->str_off = fn_pool_add(cs, idbuf, n);
                if (cs->diag_kind != DIAG_NONE) return 0;
            }
            continue;
        }

        /* Integer or Real literal (with overflow check) */
        if (isdigit((unsigned char)*p)) {
            const char *start = p;
            int32_t val = 0;
            int overflow = 0;
            int is_real = 0;
            while (isdigit((unsigned char)*p)) {
                int d = *p - '0';
                if (val > 214748364L || (val == 214748364L && d > 7)) {
                    overflow = 1;
                } else {
                    val = val * 10L + d;
                }
                p++;
            }
            /* Note: 10.EQ.10 must NOT consume '.' as decimal point!
             * Check if '.' is start of a dotted operator like .EQ., .AND., .OR. */
            if (*p == '.') {
                int dotted_op = 0;
                if (isalpha((unsigned char)p[1])) {
                    const char *q = p + 1;
                    while (isalpha((unsigned char)*q)) q++;
                    if (*q == '.') dotted_op = 1;
                }
                if (!dotted_op) {
                    is_real = 1;
                    p++;
                    while (isdigit((unsigned char)*p)) p++;
                }
            }
            if (*p == 'E' || *p == 'e' || *p == 'D' || *p == 'd') {
                is_real = 1;
                p++;
                if (*p == '+' || *p == '-') p++;
                if (!isdigit((unsigned char)*p)) {
                    fn_error(cs, DIAG_SYNTAX, line, "Malformed exponent in numeric literal");
                    return 0;
                }
                while (isdigit((unsigned char)*p)) p++;
            }
            if (is_real) {
                uint16_t rlen = (uint16_t)(p - start);
                t = emit_tok(cs, TOK_REAL, line);
                if (!t) return 0;
                t->str_off = fn_pool_add(cs, start, rlen);
                if (cs->diag_kind != DIAG_NONE) return 0;
            } else {
                if (overflow) {
                    fn_error(cs, DIAG_SEMA, line, "Integer literal overflow");
                    return 0;
                }
                t = emit_tok(cs, TOK_INT, line);
                if (!t) return 0;
                t->ival = val;
            }
            continue;
        }

        if (p[0] == '*' && p[1] == '*') {
            if (!emit_tok(cs, TOK_POW, line)) return 0;
            p += 2;
            continue;
        }
        if (p[0] == '/' && p[1] == '/') {
            if (!emit_tok(cs, TOK_CONCAT, line)) return 0;
            p += 2;
            continue;
        }

        switch (*p) {
        case '+': if (!emit_tok(cs, TOK_PLUS, line)) return 0; break;
        case '-': if (!emit_tok(cs, TOK_MINUS, line)) return 0; break;
        case '*': if (!emit_tok(cs, TOK_STAR, line)) return 0; break;
        case '/': if (!emit_tok(cs, TOK_SLASH, line)) return 0; break;
        case '=': if (!emit_tok(cs, TOK_ASSIGN, line)) return 0; break;
        case '(': if (!emit_tok(cs, TOK_LPAREN, line)) return 0; break;
        case ')': if (!emit_tok(cs, TOK_RPAREN, line)) return 0; break;
        case ',': if (!emit_tok(cs, TOK_COMMA, line)) return 0; break;
        case ':': if (!emit_tok(cs, TOK_COLON, line)) return 0; break;
        default:
            fn_error(cs, DIAG_SYNTAX, line, "Unexpected character '%c'", *p);
            return 0;
        }
        p++;
    }

    if (cs->tok_count == 1 && cs->toks[0].kind == TOK_LABEL_DEF) {
        fn_error(cs, DIAG_SYNTAX, line, "Statement label %s has no statement",
                 fn_fmt_i32(cs->toks[0].ival));
        return 0;
    }

    return emit_tok(cs, TOK_EOL, line) != NULL;
}

int lex_next_statement(CompilerState *cs, Lexer *lx) {
    uint16_t line_no = 0;
    size_t used = 0;
    int need_more = 0;
    int rrc;

    cs->stmt_buf[0] = '\0';

    while (1) {
        rrc = read_raw_line(cs, lx, lx->raw_cur, sizeof(lx->raw_cur), &line_no);
        if (rrc < 0) return -1;
        if (rrc == 0) {
            cs->tok_count = 0;
            cs->tok_pos = 0;
            emit_tok(cs, TOK_EOF, lx->phys_line);
            return 0;
        }
        if (is_comment_line(lx->raw_cur) || is_blank_line(lx->raw_cur)) {
            continue;
        }
        normalize_fixed_columns(lx->raw_cur);
        if (is_blank_line(lx->raw_cur)) {
            continue;
        }
        if (is_fixed_continuation(lx->raw_cur)) {
            fn_error(cs, DIAG_SYNTAX, line_no, "Continuation line without initial statement");
            return -1;
        }
        break;
    }

    lx->stmt_start_line = line_no;
    strip_inline_comment(lx->raw_cur);
    need_more = has_trailing_amp(lx->raw_cur);
    prepare_initial_line(lx->raw_cur, cs->stmt_buf, sizeof(cs->stmt_buf));
    used = strlen(cs->stmt_buf);

    /* Join continuation lines (classic col-6 OR trailing '&') */
    while (1) {
        uint16_t next_no = 0;
        const char *append_src = NULL;
        size_t alen;

        rrc = read_raw_line(cs, lx, lx->raw_next, sizeof(lx->raw_next), &next_no);
        if (rrc < 0) return -1;
        if (rrc == 0) {
            if (need_more) {
                fn_error(cs, DIAG_SYNTAX, line_no, "Unexpected EOF after continuation '&'");
                return -1;
            }
            break;
        }
        if (is_comment_line(lx->raw_next) || is_blank_line(lx->raw_next)) {
            continue;
        }
        normalize_fixed_columns(lx->raw_next);
        if (is_blank_line(lx->raw_next)) {
            continue;
        }
        if (is_fixed_continuation(lx->raw_next)) {
            strip_inline_comment(lx->raw_next);
            need_more = has_trailing_amp(lx->raw_next);
            append_src = lx->raw_next + 6;
        } else if (need_more) {
            strip_inline_comment(lx->raw_next);
            need_more = has_trailing_amp(lx->raw_next);
            append_src = lx->raw_next;
        } else {
            pushback_raw_line(lx, lx->raw_next, next_no);
            break;
        }

        alen = strlen(append_src);
        if (used + alen >= FN_LINE_BUF_SZ - 1) {
            fn_error(cs, DIAG_LIMIT, next_no, "Continued statement exceeds %u bytes", FN_LINE_BUF_SZ);
            return -1;
        }
        /* Concatenate directly at continuation boundary (per F77 col-7 continuation semantics) */
        memcpy(cs->stmt_buf + used, append_src, alen + 1);
        used += alen;
    }

    if (!tokenize_statement(cs, lx, cs->stmt_buf, lx->stmt_start_line)) {
        return -1;
    }
    return 1;
}
