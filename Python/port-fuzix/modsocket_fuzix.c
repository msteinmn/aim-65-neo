#include <errno.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#ifndef NO_QSTR
#include <neo_tls.h>
#endif

#include "py/runtime.h"
#include "py/mperrno.h"

typedef struct _mp_obj_socket_t {
    mp_obj_base_t base;
    int fd;
} mp_obj_socket_t;

static const mp_obj_type_t mp_type_socket;

static void parse_addr(mp_obj_t addr_in, struct sockaddr_in *sin) {
    mp_obj_t *items;
    size_t len;
    uint32_t ip;
    mp_obj_get_array(addr_in, &len, &items);
    if (len != 2) {
        mp_raise_ValueError(MP_ERROR_TEXT("addr must be (host, port)"));
    }
    const char *host = mp_obj_str_get_str(items[0]);
    int port = mp_obj_get_int(items[1]);
    if (host[0] == '\0' || strcmp(host, "0.0.0.0") == 0) {
        ip = INADDR_ANY;
    } else if (neo_resolve(host, &ip) < 0) {
        mp_raise_OSError(errno ? errno : MP_EHOSTUNREACH);
    }
    memset(sin, 0, sizeof(*sin));
    sin->sin_family = AF_INET;
    sin->sin_addr.s_addr = ip;
    sin->sin_port = htons((uint16_t)port);
}

static mp_obj_t socket_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    int af = AF_INET, stype = SOCK_STREAM, proto = 0;
    (void)n_kw;
    if (n_args >= 1) af = mp_obj_get_int(args[0]);
    if (n_args >= 2) stype = mp_obj_get_int(args[1]);
    if (n_args >= 3) proto = mp_obj_get_int(args[2]);
    int fd = socket(af, stype, proto);
    if (fd < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    mp_obj_socket_t *o = mp_obj_malloc(mp_obj_socket_t, type);
    o->fd = fd;
    return MP_OBJ_FROM_PTR(o);
}

static mp_obj_t socket_close(mp_obj_t self_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->fd >= 0) {
        close(o->fd);
        o->fd = -1;
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(socket_close_obj, socket_close);

static mp_obj_t socket_connect(mp_obj_t self_in, mp_obj_t addr_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    struct sockaddr_in sin;
    parse_addr(addr_in, &sin);
    if (connect(o->fd, (struct sockaddr *)&sin, sizeof(sin)) < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(socket_connect_obj, socket_connect);

static mp_obj_t socket_bind(mp_obj_t self_in, mp_obj_t addr_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    struct sockaddr_in sin;
    parse_addr(addr_in, &sin);
    if (bind(o->fd, (struct sockaddr *)&sin, sizeof(sin)) < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(socket_bind_obj, socket_bind);

static mp_obj_t socket_listen(size_t n_args, const mp_obj_t *args) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(args[0]);
    int backlog = (n_args >= 2) ? mp_obj_get_int(args[1]) : 4;
    if (listen(o->fd, backlog) < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(socket_listen_obj, 1, 2, socket_listen);

static mp_obj_t socket_accept(mp_obj_t self_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    struct sockaddr_in sin;
    socklen_t slen = sizeof(sin);
    int cfd = accept(o->fd, (struct sockaddr *)&sin, &slen);
    if (cfd < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    mp_obj_socket_t *c = mp_obj_malloc(mp_obj_socket_t, &mp_type_socket);
    c->fd = cfd;
    mp_obj_t addr[2] = {
        mp_obj_new_str_from_cstr(inet_ntoa(sin.sin_addr)),
        MP_OBJ_NEW_SMALL_INT(ntohs(sin.sin_port)),
    };
    mp_obj_t ret[2] = { MP_OBJ_FROM_PTR(c), mp_obj_new_tuple(2, addr) };
    return mp_obj_new_tuple(2, ret);
}
static MP_DEFINE_CONST_FUN_OBJ_1(socket_accept_obj, socket_accept);

static mp_obj_t socket_send(mp_obj_t self_in, mp_obj_t data_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    mp_buffer_info_t buf;
    mp_get_buffer_raise(data_in, &buf, MP_BUFFER_READ);
    ssize_t n = send(o->fd, buf.buf, buf.len, 0);
    if (n < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    return MP_OBJ_NEW_SMALL_INT(n);
}
static MP_DEFINE_CONST_FUN_OBJ_2(socket_send_obj, socket_send);

static mp_obj_t socket_recv(mp_obj_t self_in, mp_obj_t sz_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    mp_int_t sz = mp_obj_get_int(sz_in);
    if (sz < 0) sz = 0;
    if (sz > 512) sz = 512;
    vstr_t vstr;
    vstr_init_len(&vstr, (size_t)sz);
    ssize_t n = recv(o->fd, vstr.buf, (size_t)sz, 0);
    if (n < 0) {
        vstr_clear(&vstr);
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    vstr.len = (size_t)n;
    return mp_obj_new_bytes_from_vstr(&vstr);
}
static MP_DEFINE_CONST_FUN_OBJ_2(socket_recv_obj, socket_recv);

static mp_obj_t socket_sendto(mp_obj_t self_in, mp_obj_t data_in, mp_obj_t addr_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    mp_buffer_info_t buf;
    struct sockaddr_in sin;
    mp_get_buffer_raise(data_in, &buf, MP_BUFFER_READ);
    parse_addr(addr_in, &sin);
    ssize_t n = sendto(o->fd, buf.buf, buf.len, 0, (struct sockaddr *)&sin, sizeof(sin));
    if (n < 0) {
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    return MP_OBJ_NEW_SMALL_INT(n);
}
static MP_DEFINE_CONST_FUN_OBJ_3(socket_sendto_obj, socket_sendto);

static mp_obj_t socket_recvfrom(mp_obj_t self_in, mp_obj_t sz_in) {
    mp_obj_socket_t *o = MP_OBJ_TO_PTR(self_in);
    mp_int_t sz = mp_obj_get_int(sz_in);
    if (sz < 0) sz = 0;
    if (sz > 60) sz = 60;
    struct sockaddr_in sin;
    socklen_t slen = sizeof(sin);
    vstr_t vstr;
    vstr_init_len(&vstr, (size_t)sz);
    ssize_t n = recvfrom(o->fd, vstr.buf, (size_t)sz, 0, (struct sockaddr *)&sin, &slen);
    if (n < 0) {
        vstr_clear(&vstr);
        mp_raise_OSError(errno ? errno : MP_EIO);
    }
    vstr.len = (size_t)n;
    mp_obj_t addr[2] = {
        mp_obj_new_str_from_cstr(inet_ntoa(sin.sin_addr)),
        MP_OBJ_NEW_SMALL_INT(ntohs(sin.sin_port)),
    };
    mp_obj_t ret[2] = { mp_obj_new_bytes_from_vstr(&vstr), mp_obj_new_tuple(2, addr) };
    return mp_obj_new_tuple(2, ret);
}
static MP_DEFINE_CONST_FUN_OBJ_2(socket_recvfrom_obj, socket_recvfrom);

static const mp_rom_map_elem_t socket_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_close),    MP_ROM_PTR(&socket_close_obj) },
    { MP_ROM_QSTR(MP_QSTR_connect),  MP_ROM_PTR(&socket_connect_obj) },
    { MP_ROM_QSTR(MP_QSTR_bind),     MP_ROM_PTR(&socket_bind_obj) },
    { MP_ROM_QSTR(MP_QSTR_listen),   MP_ROM_PTR(&socket_listen_obj) },
    { MP_ROM_QSTR(MP_QSTR_accept),   MP_ROM_PTR(&socket_accept_obj) },
    { MP_ROM_QSTR(MP_QSTR_send),     MP_ROM_PTR(&socket_send_obj) },
    { MP_ROM_QSTR(MP_QSTR_recv),     MP_ROM_PTR(&socket_recv_obj) },
    { MP_ROM_QSTR(MP_QSTR_sendto),   MP_ROM_PTR(&socket_sendto_obj) },
    { MP_ROM_QSTR(MP_QSTR_recvfrom), MP_ROM_PTR(&socket_recvfrom_obj) },
};
static MP_DEFINE_CONST_DICT(socket_locals_dict, socket_locals_dict_table);

static MP_DEFINE_CONST_OBJ_TYPE(
    mp_type_socket,
    MP_QSTR_socket,
    MP_TYPE_FLAG_NONE,
    make_new, socket_make_new,
    locals_dict, &socket_locals_dict
);

static mp_obj_t mod_getaddrinfo(size_t n_args, const mp_obj_t *args) {
    const char *host = mp_obj_str_get_str(args[0]);
    int port = mp_obj_get_int(args[1]);
    uint32_t ip;
    struct in_addr ia;
    (void)n_args;
    if (neo_resolve(host, &ip) < 0) {
        mp_raise_OSError(errno ? errno : MP_EHOSTUNREACH);
    }
    ia.s_addr = ip;
    mp_obj_t sa[2] = { mp_obj_new_str_from_cstr(inet_ntoa(ia)), MP_OBJ_NEW_SMALL_INT(port) };
    mp_obj_t tup[5] = {
        MP_OBJ_NEW_SMALL_INT(AF_INET),
        MP_OBJ_NEW_SMALL_INT(SOCK_STREAM),
        MP_OBJ_NEW_SMALL_INT(0),
        MP_OBJ_NEW_QSTR(MP_QSTR_),
        mp_obj_new_tuple(2, sa),
    };
    mp_obj_t list = mp_obj_new_list(0, NULL);
    mp_obj_list_append(list, mp_obj_new_tuple(5, tup));
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_getaddrinfo_obj, 2, 6, mod_getaddrinfo);

static const mp_rom_map_elem_t mp_module_socket_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__),    MP_ROM_QSTR(MP_QSTR_socket) },
    { MP_ROM_QSTR(MP_QSTR_socket),      MP_ROM_PTR(&mp_type_socket) },
    { MP_ROM_QSTR(MP_QSTR_getaddrinfo), MP_ROM_PTR(&mod_getaddrinfo_obj) },
    { MP_ROM_QSTR(MP_QSTR_AF_INET),     MP_ROM_INT(AF_INET) },
    { MP_ROM_QSTR(MP_QSTR_SOCK_STREAM), MP_ROM_INT(SOCK_STREAM) },
    { MP_ROM_QSTR(MP_QSTR_SOCK_DGRAM),  MP_ROM_INT(SOCK_DGRAM) },
};
static MP_DEFINE_CONST_DICT(mp_module_socket_globals, mp_module_socket_globals_table);

const mp_obj_module_t MICROPY_OBJ_BASE_ALIGNMENT mp_module_socket = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&mp_module_socket_globals,
};

MP_REGISTER_MODULE(MP_QSTR_socket, mp_module_socket);
