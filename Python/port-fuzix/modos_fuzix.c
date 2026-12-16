#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#ifndef NO_QSTR
#include <unistd.h>
#include <dirent.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#endif

#include "py/runtime.h"
#include "py/mperrno.h"

static mp_obj_t os_stat(mp_obj_t path_in) {
    #ifndef NO_QSTR
    struct stat st;
    const char *path = mp_obj_str_get_str(path_in);
    if (stat(path, &st) != 0) {
        mp_raise_OSError(errno ? errno : MP_ENOENT);
    }
    mp_obj_t t[10] = {
        mp_obj_new_int_from_uint((mp_uint_t)(uint16_t)st.st_mode),
        mp_obj_new_int_from_uint((mp_uint_t)(uint16_t)st.st_ino),
        mp_obj_new_int_from_uint((mp_uint_t)(uint16_t)st.st_dev),
        MP_OBJ_NEW_SMALL_INT(st.st_nlink),
        MP_OBJ_NEW_SMALL_INT(st.st_uid),
        MP_OBJ_NEW_SMALL_INT(st.st_gid),
        mp_obj_new_int((mp_int_t)st.st_size),
        mp_obj_new_int((mp_int_t)st.st_atime),
        mp_obj_new_int((mp_int_t)st.st_mtime),
        mp_obj_new_int((mp_int_t)st.st_ctime),
    };
    return mp_obj_new_tuple(10, t);
    #else
    (void)path_in;
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_stat_obj, os_stat);

static mp_obj_t os_getcwd(void) {
    #ifndef NO_QSTR
    static char cwd_buf[128];
    if (getcwd(cwd_buf, sizeof(cwd_buf)) == NULL) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    return mp_obj_new_str(cwd_buf, strlen(cwd_buf));
    #else
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(os_getcwd_obj, os_getcwd);

static mp_obj_t os_chdir(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (chdir(mp_obj_str_get_str(path_in)) != 0) {
        mp_raise_OSError(errno ? errno : MP_ENOENT);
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
    DIR *dp = opendir(path);
    if (dp == NULL) {
        mp_raise_OSError(errno ? errno : MP_ENOENT);
    }
    struct dirent *de;
    while ((de = readdir(dp)) != NULL) {
        if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) {
            continue;
        }
        mp_obj_list_append(list, mp_obj_new_str(de->d_name, strlen(de->d_name)));
    }
    closedir(dp);
    #else
    (void)path;
    #endif
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(os_listdir_obj, 0, 1, os_listdir);

static mp_obj_t os_mkdir(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (mkdir(mp_obj_str_get_str(path_in), 0755) != 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_mkdir_obj, os_mkdir);

static mp_obj_t os_rmdir(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (rmdir(mp_obj_str_get_str(path_in)) != 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_rmdir_obj, os_rmdir);

static mp_obj_t os_remove(mp_obj_t path_in) {
    #ifndef NO_QSTR
    if (unlink(mp_obj_str_get_str(path_in)) != 0) {
        mp_raise_OSError(errno ? errno : MP_ENOENT);
    }
    #else
    (void)path_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(os_remove_obj, os_remove);

static mp_obj_t os_rename(mp_obj_t old_in, mp_obj_t new_in) {
    #ifndef NO_QSTR
    if (rename(mp_obj_str_get_str(old_in), mp_obj_str_get_str(new_in)) != 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    #else
    (void)old_in;
    (void)new_in;
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(os_rename_obj, os_rename);

static mp_obj_t os_getenv(size_t n_args, const mp_obj_t *args) {
    #ifndef NO_QSTR
    const char *key = mp_obj_str_get_str(args[0]);
    const char *val = getenv(key);
    if (val == NULL) {
        return (n_args > 1) ? args[1] : mp_const_none;
    }
    return mp_obj_new_str(val, strlen(val));
    #else
    (void)n_args; (void)args;
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(os_getenv_obj, 1, 2, os_getenv);

static mp_obj_t os_getpid(void) {
    #ifndef NO_QSTR
    return MP_OBJ_NEW_SMALL_INT(getpid());
    #else
    return MP_OBJ_NEW_SMALL_INT(0);
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(os_getpid_obj, os_getpid);

static mp_obj_t os_uname(void) {
    #ifndef NO_QSTR
    struct utsname u;
    memset(&u, 0, sizeof(u));
    uname(&u);
    mp_obj_t items[5] = {
        mp_obj_new_str(u.sysname, strlen(u.sysname)),
        mp_obj_new_str(u.nodename, strlen(u.nodename)),
        mp_obj_new_str(u.release, strlen(u.release)),
        mp_obj_new_str(u.version, strlen(u.version)),
        mp_obj_new_str(u.machine, strlen(u.machine)),
    };
    return mp_obj_new_tuple(5, items);
    #else
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(os_uname_obj, os_uname);

static const mp_rom_map_elem_t os_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_os) },
    { MP_ROM_QSTR(MP_QSTR_sep), MP_ROM_QSTR(MP_QSTR__slash_) },
    { MP_ROM_QSTR(MP_QSTR_stat), MP_ROM_PTR(&os_stat_obj) },
    { MP_ROM_QSTR(MP_QSTR_getcwd), MP_ROM_PTR(&os_getcwd_obj) },
    { MP_ROM_QSTR(MP_QSTR_chdir), MP_ROM_PTR(&os_chdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_listdir), MP_ROM_PTR(&os_listdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_mkdir), MP_ROM_PTR(&os_mkdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_rmdir), MP_ROM_PTR(&os_rmdir_obj) },
    { MP_ROM_QSTR(MP_QSTR_remove), MP_ROM_PTR(&os_remove_obj) },
    { MP_ROM_QSTR(MP_QSTR_unlink), MP_ROM_PTR(&os_remove_obj) },
    { MP_ROM_QSTR(MP_QSTR_rename), MP_ROM_PTR(&os_rename_obj) },
    { MP_ROM_QSTR(MP_QSTR_getenv), MP_ROM_PTR(&os_getenv_obj) },
    { MP_ROM_QSTR(MP_QSTR_getpid), MP_ROM_PTR(&os_getpid_obj) },
    { MP_ROM_QSTR(MP_QSTR_uname), MP_ROM_PTR(&os_uname_obj) },
};
static MP_DEFINE_CONST_DICT(os_module_globals, os_module_globals_table);

const mp_obj_module_t MICROPY_OBJ_BASE_ALIGNMENT mp_module_os_fuzix = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&os_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_os, mp_module_os_fuzix);
