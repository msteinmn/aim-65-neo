#include "forneo.h"
#include <string.h>

/* Called at the boundary between specification statements and executable statements */
int sema_validate_specs(CompilerState *cs, uint16_t line) {
    uint16_t i;

    for (i = 0; i < cs->sym_count; i++) {
        Symbol *sym = &cs->syms[i];
        if (sym->sclass == SC_INTRINSIC) {
            continue;
        }
        if (sym->type == TY_CHAR && sym->char_len == 0 &&
            sym->sclass != SC_DUMMY && sym->sclass != SC_PARAM_CONST) {
            fn_error(cs, DIAG_SEMA, line,
                     "Assumed-length CHARACTER*(*) '%s' is only valid for dummy arguments or PARAMETER",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        if (sym->sclass == SC_RETVAL && cs->unit_global_idx >= 0) {
            GlobalSym *g = &cs->globals[cs->unit_global_idx];
            if (g->ret_type == TY_VOID) {
                g->ret_type = sym->type;
            } else if (g->ret_type != sym->type) {
                fn_error(cs, DIAG_SEMA, line,
                         "FUNCTION '%s' return type conflicts with earlier call", g->name);
                return 0;
            }
            if (sym->type == TY_CHAR) {
                if (g->ret_char_len != 0 && g->ret_char_len != sym->char_len) {
                    fn_error(cs, DIAG_SEMA, line,
                             "CHARACTER FUNCTION '%s' length conflicts with earlier declaration", g->name);
                    return 0;
                }
                g->ret_char_len = sym->char_len;
            }
        }
    }

    /* Compute per-unit COMMON member byte offsets in declaration order (supports DIMENSION after COMMON) */
    /* COMMON member offset calculation */
    {
        uint16_t ci;
        uint8_t seq;
        for (ci = 0; ci < cs->common_count; ci++) {
            cs->commons[ci].unit_cursor = 0;
        }
        for (seq = 0; seq < cs->unit_common_seq; seq++) {
            for (i = 0; i < cs->sym_count; i++) {
                Symbol *sym = &cs->syms[i];
                if (sym->sclass == SC_COMMON && sym->common_order == seq && sym->common_idx >= 0) {
                    CommonBlock *cb = &cs->commons[sym->common_idx];
                    uint32_t elems = 1;
                    uint8_t d;
                    uint32_t byte_sz;
                    for (d = 0; d < sym->ndim; d++) {
                        elems *= (uint32_t)((int32_t)sym->dims[d].hi - (int32_t)sym->dims[d].lo + 1);
                    }
                    byte_sz = elems * sym->elem_size;
                    if ((uint32_t)cb->unit_cursor + byte_sz > 32768u) {
                        fn_error(cs, DIAG_LIMIT, line,
                                 "COMMON block '/%s/' exceeds 32 KB limit", cb->name);
                        return 0;
                    }
                    sym->addr_or_off = cb->unit_cursor;
                    cb->unit_cursor = (uint16_t)(cb->unit_cursor + byte_sz);
                    if (cb->unit_cursor > cb->max_size) {
                        cb->max_size = cb->unit_cursor;
                    }
                    break;
                }
            }
        }
    }
    {
        uint32_t total_common = 0;
        for (i = 0; i < cs->common_count; i++) {
            total_common += cs->commons[i].max_size;
        }
        if (total_common > 32512u) {
            fn_error(cs, DIAG_LIMIT, 0, "Total COMMON storage exceeds Bank $02 limit");
            return 0;
        }
    }
    return 1;
}

/* Compare a constant CHARACTER literal node against an uppercase F77 keyword, ignoring trailing blanks */
static int sema_char_lit_eq(const CompilerState *cs, int16_t nidx, const char *kw_upper) {
    const AstNode *n;
    const char *s;
    int len, klen, i;
    if (nidx < 0) return 0;
    n = &cs->nodes[nidx];
    if (n->kind != ND_STR) return 0;
    s = &cs->str_pool[n->ival];
    len = (int)strlen(s);
    while (len > 0 && s[len - 1] == ' ') len--;
    klen = (int)strlen(kw_upper);
    if (len != klen) return 0;
    for (i = 0; i < len; i++) {
        char c = s[i];
        if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
        if (c != kw_upper[i]) return 0;
    }
    return 1;
}

static int sema_check_lvalue(CompilerState *cs, int16_t nd_idx, const char *spec_name) {
    if (nd_idx < 0) return 1;
    if (cs->nodes[nd_idx].kind != ND_VAR && cs->nodes[nd_idx].kind != ND_ARRAY_REF) {
        fn_error(cs, DIAG_SEMA, cs->nodes[nd_idx].line,
                 "%s specifier must be an assignable variable or array element", spec_name);
        return 0;
    }
    if (cs->syms[cs->nodes[nd_idx].a].sclass == SC_PARAM_CONST) {
        fn_error(cs, DIAG_SEMA, cs->nodes[nd_idx].line,
                 "%s specifier cannot be a PARAMETER constant", spec_name);
        return 0;
    }
    return 1;
}

int sema_finalize_unit(CompilerState *cs, uint16_t end_line) {
    uint16_t i;

    /* 1. Ensure all DO loops and block IFs were closed before END */
    if (cs->ctrl_depth > 0) {
        CtrlFrame *top = &cs->ctrl_stack[cs->ctrl_depth - 1];
        if (top->kind == CTRL_DO) {
            fn_error(cs, DIAG_SEMA, end_line,
                     "Unclosed DO loop targeting label %s (opened line %u)",
                     fn_fmt_i32((int32_t)top->target_label), top->open_line);
        } else {
            fn_error(cs, DIAG_SEMA, end_line,
                     "Unclosed IF ... THEN block (opened line %u)", top->open_line);
        }
        return 0;
    }

    /* 2. Verify every referenced label was defined in this program unit */
    for (i = 0; i < cs->label_count; i++) {
        LabelEntry *le = &cs->labels[i];
        if (le->referenced && !le->defined) {
            fn_error(cs, DIAG_SEMA, le->ref_line,
                     "Undefined statement label %s", fn_fmt_i32((int32_t)le->label_num));
            return 0;
        }
        if (le->is_format && le->is_exec_target) {
            fn_error(cs, DIAG_SEMA, le->ref_line,
                     "FORMAT label %s cannot be target of GOTO or DO",
                     fn_fmt_i32((int32_t)le->label_num));
            return 0;
        }
    }

    /* Validate I/O control-list specifier types & F77 12.8/12.10 rules */
    for (i = 0; i < cs->io_spec_count; i++) {
        IoSpec *sp = &cs->io_specs[i];
        const char *sname = (sp->io_kind == IO_KIND_OPEN)      ? "OPEN"      :
                            (sp->io_kind == IO_KIND_CLOSE)     ? "CLOSE"     :
                            (sp->io_kind == IO_KIND_REWIND)    ? "REWIND"    :
                            (sp->io_kind == IO_KIND_BACKSPACE) ? "BACKSPACE" :
                            (sp->io_kind == IO_KIND_ENDFILE)   ? "ENDFILE"   :
                            (sp->io_kind == IO_KIND_INQUIRE)   ? "INQUIRE"   :
                            (sp->io_kind == IO_KIND_READ)      ? "READ"      : "WRITE";
        int16_t u  = sp->unit_expr;
        int16_t f  = sp->file_expr;
        int16_t s  = sp->status_expr;
        int16_t ac = sp->access_expr;
        int16_t fm = sp->form_expr;
        int16_t bl = sp->blank_expr;
        int16_t io = sp->iostat_expr;

        if (u >= 0) {
            if (cs->nodes[u].type == TY_CHAR &&
                (sp->io_kind == IO_KIND_READ || sp->io_kind == IO_KIND_WRITE)) {
                if (sp->io_kind == IO_KIND_WRITE && cs->nodes[u].kind == ND_STR) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[u].line,
                             "Internal file WRITE unit must be a CHARACTER variable");
                    return 0;
                }
            } else if (cs->nodes[u].type != TY_INT16 && cs->nodes[u].type != TY_INT32) {
                fn_error(cs, DIAG_SEMA, cs->nodes[u].line, "UNIT specifier must be INTEGER");
                return 0;
            }
            if (sp->io_kind != IO_KIND_INQUIRE &&
                ((cs->nodes[u].kind == ND_INT && cs->nodes[u].ival < 0) ||
                 (cs->nodes[u].kind == ND_UNOP && cs->nodes[u].a >= 0 &&
                  cs->nodes[cs->nodes[u].a].kind == ND_INT && cs->nodes[cs->nodes[u].a].ival > 0))) {
                fn_error(cs, DIAG_SEMA, cs->nodes[u].line,
                         "UNIT number in %s must be non-negative", sname);
                return 0;
            }
        }
        if (f >= 0 && cs->nodes[f].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, cs->nodes[f].line, "FILE= specifier must be CHARACTER");
            return 0;
        }
        if (s >= 0 && cs->nodes[s].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, cs->nodes[s].line, "STATUS= specifier must be CHARACTER");
            return 0;
        }
        if (ac >= 0 && cs->nodes[ac].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, cs->nodes[ac].line, "ACCESS= specifier must be CHARACTER");
            return 0;
        }
        if (fm >= 0 && cs->nodes[fm].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, cs->nodes[fm].line, "FORM= specifier must be CHARACTER");
            return 0;
        }
        if (bl >= 0 && cs->nodes[bl].type != TY_CHAR) {
            fn_error(cs, DIAG_SEMA, cs->nodes[bl].line, "BLANK= specifier must be CHARACTER");
            return 0;
        }
        if (io >= 0) {
            if (cs->nodes[io].type != TY_INT16 && cs->nodes[io].type != TY_INT32) {
                fn_error(cs, DIAG_SEMA, cs->nodes[io].line,
                         "IOSTAT= specifier must be an INTEGER variable");
                return 0;
            }
            if (!sema_check_lvalue(cs, io, "IOSTAT=")) return 0;
        }
        if (sp->io_kind == IO_KIND_INQUIRE) {
            if (sp->exist_expr >= 0) {
                if (cs->nodes[sp->exist_expr].type != TY_LOGICAL16) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[sp->exist_expr].line,
                             "INQUIRE EXIST= specifier must be a LOGICAL variable");
                    return 0;
                }
                if (!sema_check_lvalue(cs, sp->exist_expr, "EXIST=")) return 0;
            }
            if (sp->opened_expr >= 0) {
                if (cs->nodes[sp->opened_expr].type != TY_LOGICAL16) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[sp->opened_expr].line,
                             "INQUIRE OPENED= specifier must be a LOGICAL variable");
                    return 0;
                }
                if (!sema_check_lvalue(cs, sp->opened_expr, "OPENED=")) return 0;
            }
            if (sp->named_expr >= 0) {
                if (cs->nodes[sp->named_expr].type != TY_LOGICAL16) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[sp->named_expr].line,
                             "INQUIRE NAMED= specifier must be a LOGICAL variable");
                    return 0;
                }
                if (!sema_check_lvalue(cs, sp->named_expr, "NAMED=")) return 0;
            }
            if (sp->number_expr >= 0) {
                if (cs->nodes[sp->number_expr].type != TY_INT16 &&
                    cs->nodes[sp->number_expr].type != TY_INT32) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[sp->number_expr].line,
                             "INQUIRE NUMBER= specifier must be an INTEGER variable");
                    return 0;
                }
                if (!sema_check_lvalue(cs, sp->number_expr, "NUMBER=")) return 0;
            }
            if (sp->name_expr >= 0) {
                if (cs->nodes[sp->name_expr].type != TY_CHAR) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[sp->name_expr].line,
                             "INQUIRE NAME= specifier must be a CHARACTER variable");
                    return 0;
                }
                if (!sema_check_lvalue(cs, sp->name_expr, "NAME=")) return 0;
            }
            if (ac >= 0 && !sema_check_lvalue(cs, ac, "ACCESS=")) return 0;
            if (fm >= 0 && !sema_check_lvalue(cs, fm, "FORM=")) return 0;
            if (bl >= 0 && !sema_check_lvalue(cs, bl, "BLANK=")) return 0;
        }
        if (s >= 0 && cs->nodes[s].kind == ND_STR) {
            if (sp->io_kind == IO_KIND_CLOSE) {
                if (!sema_char_lit_eq(cs, s, "KEEP") &&
                    !sema_char_lit_eq(cs, s, "DELETE")) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[s].line,
                             "CLOSE STATUS= must be 'KEEP' or 'DELETE'");
                    return 0;
                }
            } else if (sp->io_kind == IO_KIND_OPEN) {
                int is_scratch = sema_char_lit_eq(cs, s, "SCRATCH");
                if (!sema_char_lit_eq(cs, s, "OLD") &&
                    !sema_char_lit_eq(cs, s, "NEW") &&
                    !sema_char_lit_eq(cs, s, "UNKNOWN") &&
                    !sema_char_lit_eq(cs, s, "REPLACE") &&
                    !is_scratch) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[s].line,
                             "OPEN STATUS= must be 'OLD', 'NEW', 'SCRATCH', 'REPLACE', or 'UNKNOWN'");
                    return 0;
                }
                if (is_scratch && f >= 0) {
                    fn_error(cs, DIAG_SEMA, cs->nodes[s].line,
                             "FILE= specifier cannot be used with STATUS='SCRATCH' (F77 12.10.1)");
                    return 0;
                }
                if (is_scratch) {
                    fn_error(cs, DIAG_UNSUPPORTED, cs->nodes[s].line,
                             "STATUS='SCRATCH' temporary files are not supported on SD-DOS");
                    return 0;
                }
            }
        }
        if (sp->io_kind == IO_KIND_OPEN && f < 0) {
            fn_error(cs, DIAG_SEMA, (u >= 0) ? cs->nodes[u].line : end_line,
                     "OPEN requires a FILE= specifier on SD-DOS");
            return 0;
        }
        if (sp->io_kind == IO_KIND_OPEN && ac >= 0 && cs->nodes[ac].kind == ND_STR &&
            !sema_char_lit_eq(cs, ac, "SEQUENTIAL")) {
            fn_error(cs, DIAG_UNSUPPORTED, cs->nodes[ac].line,
                     "Only ACCESS='SEQUENTIAL' is supported on SD-DOS");
            return 0;
        }
        if (sp->io_kind == IO_KIND_OPEN && fm >= 0 && cs->nodes[fm].kind == ND_STR &&
            !sema_char_lit_eq(cs, fm, "FORMATTED")) {
            fn_error(cs, DIAG_UNSUPPORTED, cs->nodes[fm].line,
                     "Only FORM='FORMATTED' is supported in Phase 5");
            return 0;
        }
        if (sp->io_kind == IO_KIND_OPEN && bl >= 0 && cs->nodes[bl].kind == ND_STR &&
            !sema_char_lit_eq(cs, bl, "NULL") &&
            !sema_char_lit_eq(cs, bl, "ZERO")) {
            fn_error(cs, DIAG_SEMA, cs->nodes[bl].line,
                     "OPEN BLANK= must be 'NULL' or 'ZERO'");
            return 0;
        }
    }

    /* Resolve FORMAT labels referenced by PRINT/WRITE/READ nodes (fmt_op == 1 -> label in nd->ival) */
    for (i = 0; i < cs->node_count; i++) {
        AstNode *nd = &cs->nodes[i];
        if ((nd->kind == ND_PRINT || nd->kind == ND_READ) && ((nd->op & ~IO_OP_SPEC_BIT) == 1)) {
            uint32_t flbl = (uint32_t)nd->ival;
            uint16_t fi;
            int found = -1;
            for (fi = 0; fi < cs->format_count; fi++) {
                if (cs->formats[fi].label_num == flbl) {
                    found = (int)fi;
                    break;
                }
            }
            if (found < 0) {
                fn_error(cs, DIAG_SEMA, nd->line,
                         "Label %s referenced in I/O is not a FORMAT statement",
                         fn_fmt_i32((int32_t)flbl));
                return 0;
            }
            if (nd->op & IO_OP_SPEC_BIT) {
                nd->op = (int16_t)(2 | IO_OP_SPEC_BIT);
                cs->io_specs[nd->b].fmt_op = 2;
                cs->io_specs[nd->b].fmt_b = (int16_t)found;
            } else {
                nd->op = 2;
                nd->b = (int16_t)found;
            }
        }
    }

    /* 3. Ensure FUNCTION assigns its return value variable at least once */
    if (cs->unit_kind == GLOB_FUNC) {
        int16_t ridx = sym_find(cs, cs->unit_name);
        if (ridx >= 0 && !cs->syms[ridx].used) {
            fn_error(cs, DIAG_SEMA, end_line,
                     "FUNCTION '%s' never assigns a return value", cs->unit_name);
            return 0;
        }
    }

    /* 4. Finalize SC_UNKNOWN declarations (declared in INTEGER X, never called -> SC_LOCAL)
     *    and compute static storage offsets in unit frame */
    cs->unit_static_bytes = 0;
    for (i = 0; i < cs->sym_count; i++) {
        Symbol *sym = &cs->syms[i];
        uint32_t total_elems = 1;
        uint8_t d;

        if (sym->sclass == SC_UNKNOWN) {
            sym->sclass = SC_LOCAL;
        }
        if (sym->sclass != SC_LOCAL && sym->sclass != SC_RETVAL) {
            continue;
        }
        for (d = 0; d < sym->ndim; d++) {
            uint32_t span = (uint32_t)((int32_t)sym->dims[d].hi - (int32_t)sym->dims[d].lo + 1);
            total_elems *= span;
            if (total_elems > 16384u) {
                fn_error(cs, DIAG_LIMIT, end_line,
                         "Array '%s' exceeds 32 KB static unit limit",
                         fn_pool_str(cs, sym->name_off));
                return 0;
            }
        }
        if (total_elems * sym->elem_size > 32768u ||
            (uint32_t)cs->unit_static_bytes + total_elems * sym->elem_size > 49152u) {
            fn_error(cs, DIAG_LIMIT, end_line,
                     "Unit '%s' static data exceeds Bank $02 budget", cs->unit_name);
            return 0;
        }
        sym->addr_or_off = cs->unit_static_bytes;
        cs->unit_static_bytes = (uint16_t)(cs->unit_static_bytes + total_elems * sym->elem_size);
    }

    if (cs->unit_global_idx >= 0) {
        cs->globals[cs->unit_global_idx].size_bytes = cs->unit_static_bytes;
    }

    /* 5. Validate pending DATA items in this unit (type & element bounds) */
    for (i = 0; i < cs->unit_data_count; i++) {
        const UnitDataItem *ud = &cs->unit_data[i];
        const Symbol *sym = &cs->syms[ud->sym_idx];
        uint32_t total_elems = 1;
        uint8_t d;

        if (sym->sclass != SC_LOCAL && sym->sclass != SC_COMMON) {
            fn_error(cs, DIAG_SEMA, ud->line,
                     "Invalid storage class for DATA target '%s'",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        if (sym->type != ud->val_type) {
            fn_error(cs, DIAG_SEMA, ud->line,
                     "Type mismatch in DATA for '%s' (%s vs %s)",
                     fn_pool_str(cs, sym->name_off),
                     fn_type_name(sym->type), fn_type_name(ud->val_type));
            return 0;
        }
        for (d = 0; d < sym->ndim; d++) {
            total_elems *= (uint32_t)((int32_t)sym->dims[d].hi - (int32_t)sym->dims[d].lo + 1);
        }
        if ((uint32_t)ud->elem_idx + ud->count > total_elems) {
            fn_error(cs, DIAG_SEMA, ud->line,
                     "DATA initializer exceeds element count of '%s'",
                     fn_pool_str(cs, sym->name_off));
            return 0;
        }
        /* For check-only mode, also verify non-overlapping DATA spans via data_record_span */
        if (cs->check_only) {
            int16_t tid = (sym->sclass == SC_COMMON)
                          ? (int16_t)(-(sym->common_idx + 1))
                          : (int16_t)((cs->total_units << 8) ^ ud->sym_idx);
            uint16_t boff = (uint16_t)(sym->addr_or_off + ud->elem_idx * sym->elem_size);
            if (ud->val_type == TY_CHAR) {
                const char *s_lit = fn_pool_str(cs, ud->str_off);
                if (!char_data_record(cs, tid, boff, sym->elem_size, ud->count,
                                      s_lit, (uint16_t)strlen(s_lit), ud->line)) {
                    return 0;
                }
            } else if (ud->val_type == TY_INT32 || ud->val_type == TY_REAL32) {
                uint16_t r;
                for (r = 0; r < ud->count; r++) {
                    uint16_t eb = (uint16_t)(boff + r * 4u);
                    if (!data_record_span(cs, tid, eb, 1u, (uint16_t)(ud->val32 & 0xFFFFu), ud->line) ||
                        !data_record_span(cs, tid, (uint16_t)(eb + 2u), 1u, (uint16_t)(ud->val32 >> 16), ud->line)) {
                        return 0;
                    }
                }
            } else if (!data_record_span(cs, tid, boff, ud->count, ud->val, ud->line)) {
                return 0;
            }
        }
    }


    return 1;
}

int sema_finalize_program(CompilerState *cs) {
    uint16_t i;
    int main_count = 0;

    for (i = 0; i < cs->global_count; i++) {
        GlobalSym *g = &cs->globals[i];
        if (g->kind == GLOB_MAIN) {
            main_count++;
        } else if (!g->defined) {
            fn_error(cs, DIAG_SEMA, g->first_ref_line,
                     "Unresolved external %s '%s'",
                     (g->kind == GLOB_SUB) ? "SUBROUTINE" : "FUNCTION",
                     g->name);
            return 0;
        }
    }

    if (main_count == 0) {
        fn_error(cs, DIAG_SEMA, 0, "Missing main PROGRAM unit");
        return 0;
    }
    if (main_count > 1) {
        fn_error(cs, DIAG_SEMA, 0, "Multiple main PROGRAM units in file");
        return 0;
    }
    return 1;
}
