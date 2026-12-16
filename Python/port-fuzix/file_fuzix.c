#include <stdio.h>
#include <string.h>
#include <errno.h>
#ifndef NO_QSTR
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#endif

#include "py/runtime.h"
#include "py/stream.h"
#include "py/reader.h"
#include "py/lexer.h"
#include "py/builtin.h"
#include "py/mperrno.h"

typedef struct _fuzix_reader_file_t {
    int fd;
    uint16_t pos;
    uint16_t len;
    uint8_t buf[128];
} fuzix_reader_file_t;

static mp_uint_t fuzix_reader_readbyte(void *data) {
    fuzix_reader_file_t *rf = (fuzix_reader_file_t *)data;
    #ifndef NO_QSTR
    if (rf->pos >= rf->len) {
        int n;
        do {
            n = read(rf->fd, rf->buf, sizeof(rf->buf));
        } while (n < 0 && errno == EINTR);
        if (n <= 0) {
            return MP_READER_EOF;
        }
        rf->pos = 0;
        rf->len = (uint16_t)n;
    }
    return (mp_uint_t)rf->buf[rf->pos++];
    #else
    (void)rf;
    return MP_READER_EOF;
    #endif
}

static void fuzix_reader_close(void *data) {
    fuzix_reader_file_t *rf = (fuzix_reader_file_t *)data;
    #ifndef NO_QSTR
    if (rf->fd >= 0) {
        close(rf->fd);
        rf->fd = -1;
    }
    #endif
    m_del_obj(fuzix_reader_file_t, rf);
}

mp_lexer_t *mp_lexer_new_from_file(qstr filename) {
    #ifndef NO_QSTR
    const char *path = qstr_str(filename);
    int fd = open(path, O_RDONLY, 0);
    if (fd < 0) {
        mp_raise_OSError(errno ? errno : MP_ENOENT);
    }
    fuzix_reader_file_t *rf = m_new_obj(fuzix_reader_file_t);
    rf->fd = fd;
    rf->pos = 0;
    rf->len = 0;
    mp_reader_t reader = {
        .data = rf,
        .readbyte = fuzix_reader_readbyte,
        .close = fuzix_reader_close,
    };
    return mp_lexer_new(filename, reader);
    #else
    (void)filename;
    return NULL;
    #endif
}

mp_import_stat_t mp_import_stat(const char *path) {
    #ifndef NO_QSTR
    struct stat st;
    if (stat(path, &st) == 0) {
        if (S_ISDIR(st.st_mode)) {
            return MP_IMPORT_STAT_DIR;
        }
        if (S_ISREG(st.st_mode)) {
            return MP_IMPORT_STAT_FILE;
        }
    }
    #else
    (void)path;
    #endif
    return MP_IMPORT_STAT_NO_EXIST;
}

typedef struct _mp_obj_fuzix_file_t {
    mp_obj_base_t base;
    int fd;
    bool is_text;
} mp_obj_fuzix_file_t;

static void fuzix_file_check_open(mp_obj_fuzix_file_t *self) {
    if (self->fd < 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("I/O operation on closed file"));
    }
}

static void fuzix_file_print(const mp_print_t *print, mp_obj_t self_in, mp_print_kind_t kind) {
    (void)kind;
    mp_obj_fuzix_file_t *self = MP_OBJ_TO_PTR(self_in);
    mp_printf(print, "<io.%s %d>", self->is_text ? "TextIOWrapper" : "FileIO", self->fd);
}

static mp_uint_t fuzix_file_read(mp_obj_t self_in, void *buf, mp_uint_t size, int *errcode) {
    mp_obj_fuzix_file_t *self = MP_OBJ_TO_PTR(self_in);
    fuzix_file_check_open(self);
    #ifndef NO_QSTR
    if (size == 0) {
        return 0;
    }
    size_t req = (size > 0x7FFFU) ? 0x7FFFU : (size_t)size;
    int n;
    do {
        n = read(self->fd, buf, req);
    } while (n < 0 && errno == EINTR);
    if (n < 0) {
        *errcode = errno ? errno : MP_EIO;
        return MP_STREAM_ERROR;
    }
    return (mp_uint_t)n;
    #else
    (void)buf; (void)size; (void)errcode;
    return 0;
    #endif
}

static mp_uint_t fuzix_file_write(mp_obj_t self_in, const void *buf, mp_uint_t size, int *errcode) {
    mp_obj_fuzix_file_t *self = MP_OBJ_TO_PTR(self_in);
    fuzix_file_check_open(self);
    #ifndef NO_QSTR
    if (size == 0) {
        return 0;
    }
    const uint8_t *p = (const uint8_t *)buf;
    mp_uint_t total = 0;
    while (total < size) {
        mp_uint_t rem = size - total;
        size_t chunk = (rem > 0x7FFFU) ? 0x7FFFU : (size_t)rem;
        int n;
        do {
            n = write(self->fd, p + total, chunk);
        } while (n < 0 && errno == EINTR);
        if (n < 0) {
            if (total > 0) {
                return total;
            }
            *errcode = errno ? errno : MP_EIO;
            return MP_STREAM_ERROR;
        }
        if (n == 0) {
            break;
        }
        total += (mp_uint_t)n;
    }
    return total;
    #else
    (void)buf; (void)size; (void)errcode;
    return 0;
    #endif
}

static mp_uint_t fuzix_file_ioctl(mp_obj_t self_in, mp_uint_t request, uintptr_t arg, int *errcode) {
    mp_obj_fuzix_file_t *self = MP_OBJ_TO_PTR(self_in);
    #ifndef NO_QSTR
    if (request == MP_STREAM_FLUSH) {
        fuzix_file_check_open(self);
        return 0;
    } else if (request == MP_STREAM_SEEK) {
        fuzix_file_check_open(self);
        struct mp_stream_seek_t *s = (struct mp_stream_seek_t *)arg;
        off_t pos = lseek(self->fd, (off_t)s->offset, s->whence);
        if (pos == (off_t)-1) {
            *errcode = errno ? errno : MP_EIO;
            return MP_STREAM_ERROR;
        }
        s->offset = (mp_off_t)pos;
        return 0;
    } else if (request == MP_STREAM_CLOSE) {
        if (self->fd >= 0) {
            close(self->fd);
            self->fd = -1;
        }
        return 0;
    }
    #else
    (void)self; (void)request; (void)arg;
    #endif
    *errcode = MP_EINVAL;
    return MP_STREAM_ERROR;
}

static mp_obj_t fuzix_file_fileno(mp_obj_t self_in) {
    mp_obj_fuzix_file_t *self = MP_OBJ_TO_PTR(self_in);
    fuzix_file_check_open(self);
    return MP_OBJ_NEW_SMALL_INT(self->fd);
}
static MP_DEFINE_CONST_FUN_OBJ_1(fuzix_file_fileno_obj, fuzix_file_fileno);

static const mp_rom_map_elem_t fuzix_file_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_fileno), MP_ROM_PTR(&fuzix_file_fileno_obj) },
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
static MP_DEFINE_CONST_DICT(fuzix_file_locals_dict, fuzix_file_locals_dict_table);

static const mp_stream_p_t fuzix_file_text_stream_p = {
    .read = fuzix_file_read,
    .write = fuzix_file_write,
    .ioctl = fuzix_file_ioctl,
    .is_text = true,
};

static const mp_stream_p_t fuzix_file_bin_stream_p = {
    .read = fuzix_file_read,
    .write = fuzix_file_write,
    .ioctl = fuzix_file_ioctl,
    .is_text = false,
};

static MP_DEFINE_CONST_OBJ_TYPE(
    fuzix_text_file_type,
    MP_QSTR_TextIOWrapper,
    MP_TYPE_FLAG_ITER_IS_STREAM,
    print, fuzix_file_print,
    protocol, &fuzix_file_text_stream_p,
    locals_dict, &fuzix_file_locals_dict
    );

static MP_DEFINE_CONST_OBJ_TYPE(
    fuzix_bin_file_type,
    MP_QSTR_FileIO,
    MP_TYPE_FLAG_ITER_IS_STREAM,
    print, fuzix_file_print,
    protocol, &fuzix_file_bin_stream_p,
    locals_dict, &fuzix_file_locals_dict
    );

mp_obj_t mp_builtin_open(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_file, ARG_mode, ARG_buffering, ARG_encoding };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_file, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
        { MP_QSTR_mode, MP_ARG_OBJ, {.u_rom_obj = MP_ROM_QSTR(MP_QSTR_r)} },
        { MP_QSTR_buffering, MP_ARG_INT, {.u_int = -1} },
        { MP_QSTR_encoding, MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
    };

    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args, pos_args, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    #ifndef NO_QSTR
    const char *fname = mp_obj_str_get_str(args[ARG_file].u_obj);
    const char *mode_in = mp_obj_str_get_str(args[ARG_mode].u_obj);

    int mode_rw = 0;
    int flags = 0;
    bool is_binary = false;
    bool is_plus = false;
    bool is_append = false;

    for (const char *p = mode_in; *p; p++) {
        switch (*p) {
            case 'r':
                if (mode_rw != 0) {
                    mp_raise_ValueError(MP_ERROR_TEXT("invalid mode"));
                }
                mode_rw = 'r';
                break;
            case 'w':
                if (mode_rw != 0) {
                    mp_raise_ValueError(MP_ERROR_TEXT("invalid mode"));
                }
                mode_rw = 'w';
                flags |= O_CREAT | O_TRUNC;
                break;
            case 'a':
                if (mode_rw != 0) {
                    mp_raise_ValueError(MP_ERROR_TEXT("invalid mode"));
                }
                mode_rw = 'a';
                flags |= O_CREAT | O_APPEND;
                is_append = true;
                break;
            case 'x':
                if (mode_rw != 0) {
                    mp_raise_ValueError(MP_ERROR_TEXT("invalid mode"));
                }
                mode_rw = 'x';
                flags |= O_CREAT | O_EXCL;
                break;
            case '+':
                is_plus = true;
                break;
            case 'b':
                is_binary = true;
                break;
            case 't':
                is_binary = false;
                break;
            default:
                mp_raise_ValueError(MP_ERROR_TEXT("invalid mode"));
        }
    }
    if (mode_rw == 0) {
        mode_rw = 'r';
    }
    if (is_plus) {
        flags |= O_RDWR;
    } else if (mode_rw == 'r') {
        flags |= O_RDONLY;
    } else {
        flags |= O_WRONLY;
    }

    int fd = open(fname, flags, 0666);
    if (fd < 0) {
        mp_raise_OSError(errno ? errno : MP_ENOENT);
    }
    if (is_append) {
        (void)lseek(fd, 0, SEEK_END);
    }

    mp_obj_fuzix_file_t *o = mp_obj_malloc(mp_obj_fuzix_file_t, is_binary ? &fuzix_bin_file_type : &fuzix_text_file_type);
    o->fd = fd;
    o->is_text = !is_binary;
    return MP_OBJ_FROM_PTR(o);
    #else
    return mp_const_none;
    #endif
}
MP_DEFINE_CONST_FUN_OBJ_KW(mp_builtin_open_obj, 1, mp_builtin_open);
