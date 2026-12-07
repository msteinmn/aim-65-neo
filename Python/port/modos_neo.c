#include <string.h>
#include "py/runtime.h"
#include "py/mperrno.h"

#ifndef NO_QSTR
#include <aim65neo.h>
#endif

// =============================================================================
// `os` module: SD-DOS directory & file management
// =============================================================================

static int ascii_casecmp(const char *a, const char *b) {
    while (*a && *b) {
        char ca = *a++;
        char cb = *b++;
        if (ca >= 'a' && ca <= 'z') ca -= 32;
        if (cb >= 'a' && cb <= 'z') cb -= 32;
        if (ca != cb) return (int)(unsigned char)ca - (int)(unsigned char)cb;
    }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}

static mp_obj_t make_stat_tuple(uint16_t mode, uint16_t ino, uint32_t size) {
    mp_obj_t t[10] = {
        MP_OBJ_NEW_SMALL_INT(mode),
        MP_OBJ_NEW_SMALL_INT(ino),
        MP_OBJ_NEW_SMALL_INT(0),
        MP_OBJ_NEW_SMALL_INT(1),
        MP_OBJ_NEW_SMALL_INT(0),
        MP_OBJ_NEW_SMALL_INT(0),
        mp_obj_new_int_from_uint((mp_uint_t)size),
        MP_OBJ_NEW_SMALL_INT(0),
        MP_OBJ_NEW_SMALL_INT(0),
        MP_OBJ_NEW_SMALL_INT(0),
    };
    return mp_obj_new_tuple(10, t);
}

static mp_obj_t os_stat(mp_obj_t path_in) {
    #ifndef NO_QSTR
    const char *raw = mp_obj_str_get_str(path_in);
    char buf[128];
    size_t len = strlen(raw);
    if (len == 0 || len >= sizeof(buf)) {
        mp_raise_OSError(MP_ENOENT);
    }
    memcpy(buf, raw, len + 1);
    while (len > 1 && (buf[len - 1] == '/' || buf[len - 1] == '\\')) {
        buf[--len] = '\0';
    }
    if (strcmp(buf, "/") == 0 || strcmp(buf, ".") == 0 || strcmp(buf, "..") == 0) {
        if (sd_opendir(buf) != 0) {
            mp_raise_OSError(MP_ENOENT);
        }
        sd_closedir();
        return make_stat_tuple(0x4000, 0, 0);
    }

    const char *dir = ".";
    const char *base = buf;
    char *slash = strrchr(buf, '/');
    char *bslash = strrchr(buf, '\\');
    if (bslash != NULL && (slash == NULL || bslash > slash)) {
        slash = bslash;
    }
    if (slash != NULL) {
        base = slash + 1;
        if (slash == buf) {
            dir = "/";
        } else {
            *slash = '\0';
            dir = buf;
        }
    }
    if (*base == '\0') {
        mp_raise_OSError(MP_ENOENT);
    }
    if (sd_opendir(dir) != 0) {
        mp_raise_OSError(MP_ENOENT);
    }
    sd_dirent_t ent;
    bool found = false;
    while (sd_readdir(&ent) == 1) {
        if (ascii_casecmp(ent.name, base) == 0) {
            found = true;
            break;
        }
    }
    sd_closedir();
    if (!found) {
        mp_raise_OSError(MP_ENOENT);
    }
    uint16_t mode = (ent.attr & SD_ATTR_DIR) ? 0x4000 : 0x8000;
    return make_stat_tuple(mode, ent.cluster, ent.size);
    #else
    (void)path_in;
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_stat_obj, os_stat);

static mp_obj_t os_getcwd(void) {
    #ifndef NO_QSTR
    char buf[128];
    if (sd_getcwd(buf, sizeof(buf)) != 0) {
        mp_raise_OSError(MP_EIO);
    }
    return mp_obj_new_str(buf, strlen(buf));
    #else
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(os_getcwd_obj, os_getcwd);

static mp_obj_t os_chdir(mp_obj_t path_in) {
    #ifndef NO_QSTR
    const char *path = mp_obj_str_get_str(path_in);
    if (sd_chdir(path) != 0) {
        mp_raise_OSError(MP_ENOENT);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_chdir_obj, os_chdir);

static mp_obj_t os_listdir(size_t n_args, const mp_obj_t *args) {
    const char *path = (n_args > 0) ? mp_obj_str_get_str(args[0]) : ".";
    mp_obj_t list = mp_obj_new_list(0, NULL);
    #ifndef NO_QSTR
    if (sd_opendir(path) != 0) {
        mp_raise_OSError(MP_ENOENT);
    }
    sd_dirent_t ent;
    while (sd_readdir(&ent) == 1) {
        mp_obj_list_append(list, mp_obj_new_str(ent.name, strlen(ent.name)));
    }
    sd_closedir();
    #else
    (void)path;
    #endif
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(os_listdir_obj, 0, 1, os_listdir);

static mp_obj_t os_mkdir(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (sd_mkdir(mp_obj_str_get_str(path_in)) != 0) {
        mp_raise_OSError(MP_EIO);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_mkdir_obj, os_mkdir);

static mp_obj_t os_rmdir(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (sd_rmdir(mp_obj_str_get_str(path_in)) != 0) {
        mp_raise_OSError(MP_EIO);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_rmdir_obj, os_rmdir);

static mp_obj_t os_remove(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (sd_unlink(mp_obj_str_get_str(path_in)) != 0) {
        mp_raise_OSError(MP_ENOENT);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_remove_obj, os_remove);

static mp_obj_t os_rename(mp_obj_t old_in, mp_obj_t new_in) {
    #ifndef NO_QSTR
    if (sd_rename(mp_obj_str_get_str(old_in), mp_obj_str_get_str(new_in)) != 0) {
        mp_raise_OSError(MP_EIO);
    }
    #else
    (void)old_in;
    (void)new_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(os_rename_obj, os_rename);

static const mp_rom_map_elem_t os_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_os) },
    { MP_ROM_QSTR(MP_QSTR_stat), MP_ROM_PTR(&os_stat_obj) },
    { MP_ROM_QSTR(MP_QSTR_getcwd), MP_ROM_PTR(&os_getcwd_obj) },
    { MP_ROM_QSTR(MP_QSTR_chdir), MP_ROM_PTR(&os_chdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_listdir), MP_ROM_PTR(&os_listdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_mkdir), MP_ROM_PTR(&os_mkdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_rmdir), MP_ROM_PTR(&os_rmdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_remove), MP_ROM_PTR(&os_remove_obj) },
    { MP_ROM_QSTR(MP_QSTR_unlink), MP_ROM_PTR(&os_remove_obj) },
    { MP_ROM_QSTR(MP_QSTR_rename), MP_ROM_PTR(&os_rename_obj) },
};
static MP_DEFINE_CONST_DICT(os_module_globals, os_module_globals_table);

const mp_obj_module_t MICROPY_OBJ_BASE_ALIGNMENT mp_module_os_neo = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&os_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_os, mp_module_os_neo);
