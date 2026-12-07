#include <stdio.h>
#include <string.h>
#include "py/runtime.h"
#include "py/stream.h"
#include "py/reader.h"
#include "py/lexer.h"
#include "py/builtin.h"
#include "py/mperrno.h"

#ifndef NO_QSTR
#include <aim65neo.h>
#endif

// =============================================================================
// Module / Script File Lexer & Import Stat (used by import and pyexec_file)
// =============================================================================

typedef struct _neo_reader_file_t {
    FILE *fp;
} neo_reader_file_t;

static mp_uint_t neo_reader_readbyte(void *data) {
    neo_reader_file_t *rf = (neo_reader_file_t *)data;
    int c = fgetc(rf->fp);
    if (c == EOF) {
        return MP_READER_EOF;
    }
    return (mp_uint_t)(uint8_t)c;
}

static void neo_reader_close(void *data) {
    neo_reader_file_t *rf = (neo_reader_file_t *)data;
    if (rf->fp != NULL) {
        fclose(rf->fp);
        rf->fp = NULL;
    }
    m_del_obj(neo_reader_file_t, rf);
}

mp_lexer_t *mp_lexer_new_from_file(qstr filename) {
    const char *path = qstr_str(filename);
    FILE *fp = fopen(path, "rb");
    if (fp == NULL) {
        mp_raise_OSError(MP_ENOENT);
    }
    neo_reader_file_t *rf = m_new_obj(neo_reader_file_t);
    rf->fp = fp;
    mp_reader_t reader = {
        .data = rf,
        .readbyte = neo_reader_readbyte,
        .close = neo_reader_close,
    };
    return mp_lexer_new(filename, reader);
}

mp_import_stat_t mp_import_stat(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (fp != NULL) {
        fclose(fp);
        return MP_IMPORT_STAT_FILE;
    }
    #ifndef NO_QSTR
    if (sd_opendir(path) == 0) {
        sd_closedir();
        return MP_IMPORT_STAT_DIR;
    }
    #endif
    return MP_IMPORT_STAT_NO_EXIST;
}

// =============================================================================
// Python open() Built-in Stream Object (backed by C runtime FILE *)
// =============================================================================

typedef struct _mp_obj_neo_file_t {
    mp_obj_base_t base;
    FILE *fp;
    bool is_text;
} mp_obj_neo_file_t;

static void neo_file_check_open(mp_obj_neo_file_t *self) {
    if (self->fp == NULL) {
        mp_raise_ValueError(MP_ERROR_TEXT("I/O operation on closed file"));
    }
}

static void neo_file_print(const mp_print_t *print, mp_obj_t self_in, mp_print_kind_t kind) {
    (void)kind;
    mp_obj_neo_file_t *self = MP_OBJ_TO_PTR(self_in);
    mp_printf(print, "<FileIO %s>", self->fp ? "open" : "closed");
}

static mp_uint_t neo_file_read(mp_obj_t self_in, void *buf, mp_uint_t size, int *errcode) {
    mp_obj_neo_file_t *self = MP_OBJ_TO_PTR(self_in);
    neo_file_check_open(self);
    size_t n = fread(buf, 1, (size_t)size, self->fp);
    if (n == 0 && ferror(self->fp)) {
        *errcode = MP_EIO;
        return MP_STREAM_ERROR;
    }
    return (mp_uint_t)n;
}

static mp_uint_t neo_file_write(mp_obj_t self_in, const void *buf, mp_uint_t size, int *errcode) {
    mp_obj_neo_file_t *self = MP_OBJ_TO_PTR(self_in);
    neo_file_check_open(self);
    size_t n = fwrite(buf, 1, (size_t)size, self->fp);
    if (n < (size_t)size && ferror(self->fp)) {
        *errcode = MP_EIO;
        return MP_STREAM_ERROR;
    }
    return (mp_uint_t)n;
}

static mp_uint_t neo_file_ioctl(mp_obj_t self_in, mp_uint_t request, uintptr_t arg, int *errcode) {
    mp_obj_neo_file_t *self = MP_OBJ_TO_PTR(self_in);
    if (request == MP_STREAM_FLUSH) {
        neo_file_check_open(self);
        if (fflush(self->fp) != 0) {
            *errcode = MP_EIO;
            return MP_STREAM_ERROR;
        }
        return 0;
    } else if (request == MP_STREAM_SEEK) {
        neo_file_check_open(self);
        struct mp_stream_seek_t *s = (struct mp_stream_seek_t *)arg;
        if (fseek(self->fp, (long)s->offset, s->whence) != 0) {
            *errcode = MP_EIO;
            return MP_STREAM_ERROR;
        }
        long pos = ftell(self->fp);
        if (pos < 0) {
            *errcode = MP_EIO;
            return MP_STREAM_ERROR;
        }
        s->offset = (mp_off_t)pos;
        return 0;
    } else if (request == MP_STREAM_CLOSE) {
        if (self->fp != NULL) {
            fclose(self->fp);
            self->fp = NULL;
        }
        return 0;
    }
    *errcode = MP_EINVAL;
    return MP_STREAM_ERROR;
}

static const mp_rom_map_elem_t neo_file_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_read), MP_ROM_PTR(&mp_stream_read_obj) },
    { MP_ROM_QSTR(MP_QSTR_readinto), MP_ROM_PTR(&mp_stream_readinto_obj) },
    { MP_ROM_QSTR(MP_QSTR_readline), MP_ROM_PTR(&mp_stream_unbuffered_readline_obj) },
    { MP_ROM_QSTR(MP_QSTR_readlines), MP_ROM_PTR(&mp_stream_unbuffered_readlines_obj) },
    { MP_ROM_QSTR(MP_QSTR_write), MP_ROM_PTR(&mp_stream_write_obj) },
    { MP_ROM_QSTR(MP_QSTR_flush), MP_ROM_PTR(&mp_stream_flush_obj) },
    { MP_ROM_QSTR(MP_QSTR_seek), MP_ROM_PTR(&mp_stream_seek_obj) },
    { MP_ROM_QSTR(MP_QSTR_tell), MP_ROM_PTR(&mp_stream_tell_obj) },
    { MP_ROM_QSTR(MP_QSTR_close), MP_ROM_PTR(&mp_stream_close_obj) },
    { MP_ROM_QSTR(MP_QSTR___enter__), MP_ROM_PTR(&mp_identity_obj) },
    { MP_ROM_QSTR(MP_QSTR___exit__), MP_ROM_PTR(&mp_stream___exit___obj) },
};
static MP_DEFINE_CONST_DICT(neo_file_locals_dict, neo_file_locals_dict_table);

static const mp_stream_p_t neo_file_text_stream_p = {
    .read = neo_file_read,
    .write = neo_file_write,
    .ioctl = neo_file_ioctl,
    .is_text = true,
};

static const mp_stream_p_t neo_file_bin_stream_p = {
    .read = neo_file_read,
    .write = neo_file_write,
    .ioctl = neo_file_ioctl,
    .is_text = false,
};

static MP_DEFINE_CONST_OBJ_TYPE(
    neo_text_file_type,
    MP_QSTR_TextIOWrapper,
    MP_TYPE_FLAG_ITER_IS_STREAM,
    print, neo_file_print,
    protocol, &neo_file_text_stream_p,
    locals_dict, &neo_file_locals_dict
    );

static MP_DEFINE_CONST_OBJ_TYPE(
    neo_bin_file_type,
    MP_QSTR_FileIO,
    MP_TYPE_FLAG_ITER_IS_STREAM,
    print, neo_file_print,
    protocol, &neo_file_bin_stream_p,
    locals_dict, &neo_file_locals_dict
    );

mp_obj_t mp_builtin_open(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_file, ARG_mode };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_file, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
        { MP_QSTR_mode, MP_ARG_OBJ, {.u_rom_obj = MP_ROM_QSTR(MP_QSTR_r)} },
    };

    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args, pos_args, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    const char *fname = mp_obj_str_get_str(args[ARG_file].u_obj);
    const char *mode_in = mp_obj_str_get_str(args[ARG_mode].u_obj);

    bool is_binary = (strchr(mode_in, 'b') != NULL);
    char cmode[4] = { 'r', 0, 0, 0 };
    if (strchr(mode_in, 'w') != NULL) {
        cmode[0] = 'w';
    } else if (strchr(mode_in, 'a') != NULL) {
        cmode[0] = 'a';
    }
    if (strchr(mode_in, '+') != NULL) {
        cmode[1] = '+';
        cmode[2] = is_binary ? 'b' : 0;
    } else if (is_binary) {
        cmode[1] = 'b';
    }

    FILE *fp = fopen(fname, cmode);
    if (fp == NULL) {
        mp_raise_OSError(MP_ENOENT);
    }

    mp_obj_neo_file_t *o = mp_obj_malloc(mp_obj_neo_file_t, is_binary ? &neo_bin_file_type : &neo_text_file_type);
    o->fp = fp;
    o->is_text = !is_binary;
    return MP_OBJ_FROM_PTR(o);
}
MP_DEFINE_CONST_FUN_OBJ_KW(mp_builtin_open_obj, 1, mp_builtin_open);
