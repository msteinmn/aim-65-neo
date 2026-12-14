#include <stdint.h>

typedef void *mp_obj_t;

extern mp_obj_t mp_unary_op(int op, mp_obj_t arg);
extern int get_token_kind(void *lex);
extern mp_obj_t parse_arg(void *lex, int rule);
extern void use_buf(mp_obj_t *buf);

mp_obj_t test_phi_merge(void *lex, int rule, mp_obj_t *sp) {
    mp_obj_t buf[6];
    mp_obj_t arg0 = parse_arg(lex, rule);
    int kind = get_token_kind(lex);
    buf[0] = parse_arg(lex, rule + 1);
    use_buf(buf);

    if (arg0 != (mp_obj_t)0) {
        int op;
        if (kind == 65) {
            op = 2;
        } else {
            op = kind - 62;
        }
        arg0 = mp_unary_op(op, arg0);
    }

    sp[0] = buf[0];
    return arg0;
}
