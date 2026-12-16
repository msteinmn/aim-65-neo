#ifndef MICROPY_INCLUDED_AIM65NEO_FUZIX_MPCONFIGPORT_H
#define MICROPY_INCLUDED_AIM65NEO_FUZIX_MPCONFIGPORT_H

#include <stdint.h>
#include <stddef.h>
#include <limits.h>

/* FUZIX limits.h omits C99 64-bit long long limits needed by py/misc.h */
#ifndef LLONG_MAX
#define LLONG_MAX   9223372036854775807LL
#endif
#ifndef LLONG_MIN
#define LLONG_MIN   (-LLONG_MAX - 1LL)
#endif
#ifndef ULLONG_MAX
#define ULLONG_MAX  18446744073709551615ULL
#endif

/* Prevent duplicate `typedef unsigned int uint;` between FUZIX sys/types.h and py/misc.h */
#include <sys/types.h>
#ifndef SSIZE_MAX
#define SSIZE_MAX INT16_MAX
#endif

typedef int32_t mp_off_t;

#ifdef __CALYPSI__

#define MP_NORETURN                 _Noreturn
#define MICROPY_OBJ_BASE_ALIGNMENT  __attribute__((aligned(4)))

#define MICROPY_NO_ALLOCA           (1)
#define __builtin_expect(x, v)      (x)
static inline float nanf(const char *s) {
    (void)s;
    union { uint32_t u; float f; } u = { 0x7fc00000UL };
    return u.f;
}
static inline float nearbyintf(float x) {
    extern float roundf(float);
    return roundf(x);
}
#else
#include <sys/types.h>
#include <alloca.h>
#endif

// Object representation B (30-bit small ints / QSTRs, 2-byte aligned pointers)
#define MICROPY_OBJ_REPR                    (MICROPY_OBJ_REPR_B)
#ifndef NO_QSTR
#define MICROPY_NLR_SETJMP                  (0)
#define MICROPY_NLR_65816                   (1)
#else
#define MICROPY_NLR_SETJMP                  (0)
#endif
#define MICROPY_GCREGS_SETJMP               (1)

#define MICROPY_ENABLE_GC                   (1)
#define MICROPY_GC_SPLIT_HEAP               (1)
#define MICROPY_GC_UNALIGNED_ROOT_SECTION   (1)
#define MICROPY_STACK_CHECK                 (1)

// Core language & REPL features
#define MICROPY_CONFIG_ROM_LEVEL            (MICROPY_CONFIG_ROM_LEVEL_BASIC_FEATURES)
#define MICROPY_ENABLE_COMPILER             (1)
#define MICROPY_HELPER_REPL                 (1)
#define MICROPY_REPL_AUTO_INDENT            (1)
#define MICROPY_KBD_EXCEPTION               (1)
#define MICROPY_ENABLE_EXTERNAL_IMPORT      (1)
#define MICROPY_ALLOC_PATH_MAX              (128)
#define MICROPY_ALLOC_PARSE_CHUNK_INIT      (64)

// VM poll hook checks async SIGINT flag set by FUZIX signal handler
extern volatile uint8_t fuzix_mp_sigint_pending;
extern void fuzix_mp_handle_sigint(void);
#define MICROPY_VM_HOOK_INIT
#define MICROPY_VM_HOOK_POLL                if (fuzix_mp_sigint_pending) { fuzix_mp_handle_sigint(); }
#define MICROPY_VM_HOOK_LOOP                MICROPY_VM_HOOK_POLL
#define MICROPY_VM_HOOK_RETURN              MICROPY_VM_HOOK_POLL

#define MICROPY_ENABLE_SCHEDULER            (1)
#define MICROPY_SCHEDULER_DEPTH             (8)

// Arbitrary-precision ints + Bank $25 Math_ROM.raw single-precision float
#define MICROPY_LONGINT_IMPL                (MICROPY_LONGINT_IMPL_MPZ)
#define MICROPY_PY_BUILTINS_SET             (1)
#define MICROPY_PY_BUILTINS_MEMORYVIEW      (1)
#define MICROPY_PY_BUILTINS_MEMORYVIEW_ITEMSIZE (1)
#define MICROPY_PY_ARRAY_SLICE_ASSIGN       (1)
#define MICROPY_PY_BUILTINS_STR_SPLITLINES  (1)

#define MICROPY_FLOAT_IMPL                  (MICROPY_FLOAT_IMPL_FLOAT)
#define MICROPY_PY_BUILTINS_COMPLEX         (0)
#define MICROPY_PY_MATH                     (1)
#define MICROPY_PY_MATH_SPECIAL_FUNCTIONS   (0)

#define MICROPY_PY_IO                       (1)
#define MICROPY_PY_IO_IOBASE                (1)
#define MICROPY_PY_SYS_STDFILES             (1)
#define MICROPY_PY_SYS_MAXSIZE              (1)
#define MICROPY_PY_SYS_PLATFORM             "fuzix-aim65-neo"
#define MICROPY_PY_SYS_EXIT                 (1)
#define MICROPY_PY_GC                       (1)
#define MICROPY_PY_ARRAY                    (1)
#define MICROPY_PY_COLLECTIONS              (1)
#define MICROPY_PY_STRUCT                   (1)
#define MICROPY_PY_ERRNO                    (1)
#define MICROPY_PY_ERRNO_LIST \
    X(EPERM) \
    X(ENOENT) \
    X(EIO) \
    X(EBADF) \
    X(EAGAIN) \
    X(ENOMEM) \
    X(EACCES) \
    X(EEXIST) \
    X(ENODEV) \
    X(EISDIR) \
    X(EINVAL) \
    X(EOPNOTSUPP) \
    X(EADDRINUSE) \
    X(ECONNRESET) \
    X(ENOBUFS) \
    X(ENOTCONN) \
    X(ETIMEDOUT) \
    X(ECONNREFUSED) \
    X(EHOSTUNREACH) \
    X(EALREADY) \
    X(EINPROGRESS)

#define MICROPY_VFS                         (0)
#define MICROPY_READER_POSIX                (0)
#define MICROPY_PY_OS                       (0)

#define MICROPY_PORT_BUILTINS \
    { MP_ROM_QSTR(MP_QSTR_open), MP_ROM_PTR(&mp_builtin_open_obj) },

#define MP_STATE_PORT MP_STATE_VM

// Under FUZIX userland, never execute SEI/CLI; process state is isolated per process
#define MICROPY_BEGIN_ATOMIC_SECTION()      (0U)
#define MICROPY_END_ATOMIC_SECTION(state)   ((void)(state))

#define MICROPY_PY_TIME                     (1)
#define MICROPY_PY_TIME_TIME_TIME_NS        (0)
#define MICROPY_PY_TIME_INCLUDEFILE         "modtime_fuzix.c"

#define MICROPY_PY_MACHINE                          (1)
#define MICROPY_PY_MACHINE_INCLUDEFILE              "modmachine_fuzix.c"
#define MICROPY_PY_MACHINE_MEMX                     (1)
#define MICROPY_PY_MACHINE_RESET                    (1)
#define MICROPY_PY_MACHINE_DISABLE_IRQ_ENABLE_IRQ   (0)
#define MICROPY_PY_MACHINE_BARE_METAL_FUNCS         (0)
#define MICROPY_PY_MACHINE_SIGNAL                   (1)
#define MICROPY_PY_MACHINE_PIN_MAKE_NEW             mp_pin_make_new
#define MICROPY_PY_MACHINE_SOFTSPI                  (1)

#define MICROPY_MACHINE_MEM_GET_READ_ADDR           fuzix_mem_get_read_addr
#define MICROPY_MACHINE_MEM_GET_WRITE_ADDR          fuzix_mem_get_write_addr

extern const struct _mp_obj_type_t machine_rtc_type;
extern const struct _mp_obj_type_t machine_pin_type;
extern const struct _mp_obj_fun_builtin_var_t fuzix_machine_freq_obj;
extern const struct _mp_obj_fun_builtin_fixed_t fuzix_machine_unique_id_obj;

#define MICROPY_PY_MACHINE_EXTRA_GLOBALS \
    { MP_ROM_QSTR(MP_QSTR_freq), MP_ROM_PTR(&fuzix_machine_freq_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_unique_id), MP_ROM_PTR(&fuzix_machine_unique_id_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_RTC), MP_ROM_PTR(&machine_rtc_type) }, \
    { MP_ROM_QSTR(MP_QSTR_Pin), MP_ROM_PTR(&machine_pin_type) },

#define MICROPY_HW_BOARD_NAME               "AIM-65 NEO (FUZIX)"
#define MICROPY_HW_MCU_NAME                 "W65C816S"

#endif // MICROPY_INCLUDED_AIM65NEO_FUZIX_MPCONFIGPORT_H
