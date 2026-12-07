#ifndef MICROPY_INCLUDED_AIM65NEO_MPCONFIGPORT_H
#define MICROPY_INCLUDED_AIM65NEO_MPCONFIGPORT_H

#include <stdint.h>
#include <stddef.h>

// =============================================================================
// Calypsi 65816 Target Type & Attribute Mapping (--code-model=large --data-model=large)
// =============================================================================
// In Calypsi's large data model:
//   - void * (__far) is 4 bytes in memory (24-bit address)
//   - int, size_t, ptrdiff_t are 16-bit
//   - long is 32-bit
typedef int32_t mp_off_t;

#ifdef __CALYPSI__
#ifndef _SSIZE_T_DEFINED
#define _SSIZE_T_DEFINED
// Signed 16-bit counterpart to Calypsi's 16-bit size_t so unsigned size_t
// differences (e.g. backward jump offsets in emitbc.c) convert with proper sign.
typedef int16_t ssize_t;
#ifndef SSIZE_MAX
#define SSIZE_MAX INT16_MAX
#endif
#endif

#define MP_NORETURN                 _Noreturn
// Calypsi 5.18 obeys aligned(N) on struct members; aligning mp_obj_base_t.type
// to 2 bytes keeps bit 0 clear on all static/ROM objects for MICROPY_OBJ_REPR_B.
#define MICROPY_OBJ_BASE_ALIGNMENT  __attribute__((aligned(4)))

#define MICROPY_NO_ALLOCA           (1)
#define __builtin_expect(x, v)      (x)
#define signbit(x)                  __builtin_signbit(x)
static inline float nanf(const char *s) {
    (void)s;
    union { uint32_t u; float f; } u = { 0x7fc00000UL };
    return u.f;
}
float nearbyintf(float);
#else
#include <sys/types.h>
#include <alloca.h>
#endif

// =============================================================================
// Object Representation, Memory, and Exception Handling
// =============================================================================
// REPR_B uses bit 0 = 0 for object pointers (2-byte aligned) and bit 0 = 1
// for 30-bit small ints / interned QSTRs / immediates.
#define MICROPY_OBJ_REPR                    (MICROPY_OBJ_REPR_B)
#ifndef NO_QSTR
#define MICROPY_NLR_SETJMP                  (0)
#define MICROPY_NLR_65816                   (1)
#else
#define MICROPY_NLR_SETJMP                  (0)
#endif
#define MICROPY_GCREGS_SETJMP               (1)

#define MICROPY_ENABLE_GC                   (1)
// Split heap lets us register multiple <=32 KB slices across SRAM banks $10-$1D
// so no single GC area crosses a 64 KB bank boundary or overflows 16-bit ptrdiff_t.
#define MICROPY_GC_SPLIT_HEAP               (1)
#define MICROPY_GC_UNALIGNED_ROOT_SECTION   (1)
#define MICROPY_STACK_CHECK                 (1)

// =============================================================================
// Compiler, Interactive REPL, and Core Feature Level
// =============================================================================
#define MICROPY_CONFIG_ROM_LEVEL            (MICROPY_CONFIG_ROM_LEVEL_BASIC_FEATURES)

#define MICROPY_ENABLE_COMPILER             (1)
#define MICROPY_HELPER_REPL                 (1)
#define MICROPY_REPL_AUTO_INDENT            (1)
#define MICROPY_KBD_EXCEPTION               (1)
#define MICROPY_ENABLE_EXTERNAL_IMPORT      (1)
#define MICROPY_ALLOC_PATH_MAX              (128)
#define MICROPY_ALLOC_PARSE_CHUNK_INIT      (64)

// Poll UART every 256 bytecode instructions so Ctrl-C interrupts infinite loops
extern void neo_mp_poll_intr(void);
extern volatile unsigned char neo_via_irq_pending;
extern void neo_via_irq_dispatch(void);
#define MICROPY_VM_HOOK_COUNT               (64)
#define MICROPY_VM_HOOK_INIT                static unsigned int vm_hook_div = MICROPY_VM_HOOK_COUNT;
#define MICROPY_VM_HOOK_POLL                if (neo_via_irq_pending) { neo_via_irq_dispatch(); } if (--vm_hook_div == 0) { vm_hook_div = MICROPY_VM_HOOK_COUNT; neo_mp_poll_intr(); }
#define MICROPY_VM_HOOK_LOOP                MICROPY_VM_HOOK_POLL
#define MICROPY_VM_HOOK_RETURN              MICROPY_VM_HOOK_POLL

// Deferred hardware IRQ callback scheduler (Pin.irq / Timer)
#define MICROPY_ENABLE_SCHEDULER            (1)
#define MICROPY_SCHEDULER_DEPTH             (8)


// =============================================================================
// Numeric Types & Built-in Modules
// =============================================================================
// 30-bit signed small ints (-536,870,912 .. +536,870,911) with REPR_B.
// Change to MICROPY_LONGINT_IMPL_MPZ if arbitrary-precision ints are needed.
#define MICROPY_LONGINT_IMPL                (MICROPY_LONGINT_IMPL_MPZ)
#define MICROPY_PY_BUILTINS_SET             (1)
#define MICROPY_PY_BUILTINS_MEMORYVIEW      (1)
#define MICROPY_PY_BUILTINS_MEMORYVIEW_ITEMSIZE (1)
#define MICROPY_PY_ARRAY_SLICE_ASSIGN       (1)
#define MICROPY_PY_BUILTINS_STR_SPLITLINES  (1)

// 32-bit IEEE-754 single-precision float (matches Calypsi --32bit-doubles)
#define MICROPY_FLOAT_IMPL                  (MICROPY_FLOAT_IMPL_FLOAT)
#define MICROPY_PY_BUILTINS_COMPLEX         (0)
#define MICROPY_PY_MATH                     (1)
#define MICROPY_PY_MATH_SPECIAL_FUNCTIONS   (0)

#define MICROPY_PY_IO                       (1)
#define MICROPY_PY_IO_IOBASE                (1)
#define MICROPY_PY_SYS_STDFILES             (1)
#define MICROPY_PY_SYS_MAXSIZE              (1)
#define MICROPY_PY_SYS_PLATFORM             "aim65-neo"
#define MICROPY_PY_GC                       (1)
#define MICROPY_PY_ARRAY                    (1)
#define MICROPY_PY_COLLECTIONS              (1)
#define MICROPY_PY_STRUCT                   (1)
#define MICROPY_PY_ERRNO                    (1)

// Disable upstream VFS/extmod os; port/file_neo.c and port/modos_neo.c bind
// open(), import, and os.* directly to AIM-65 NEO's C runtime & SD-DOS.
#define MICROPY_VFS                         (0)
#define MICROPY_READER_POSIX                (0)
#define MICROPY_PY_OS                       (0)

#define MICROPY_PORT_BUILTINS \
    { MP_ROM_QSTR(MP_QSTR_open), MP_ROM_PTR(&mp_builtin_open_obj) },

#define MP_STATE_PORT MP_STATE_VM

// =============================================================================
// Machine & Time Modules (Milestone M0)
// =============================================================================
#ifndef NO_QSTR
extern uint16_t neo_disable_irq(void);
extern void neo_enable_irq(uint16_t state);
#define MICROPY_BEGIN_ATOMIC_SECTION()      neo_disable_irq()
#define MICROPY_END_ATOMIC_SECTION(state)   neo_enable_irq((uint16_t)(state))
#else
#define MICROPY_BEGIN_ATOMIC_SECTION()      (0)
#define MICROPY_END_ATOMIC_SECTION(state)   ((void)(state))
#endif

#define MICROPY_PY_TIME                             (1)
#define MICROPY_PY_TIME_TIME_TIME_NS                (0)
#define MICROPY_PY_TIME_INCLUDEFILE                 "modtime_neo.c"

#define MICROPY_PY_MACHINE                          (1)
#define MICROPY_PY_MACHINE_INCLUDEFILE              "modmachine_neo.c"
#define MICROPY_PY_MACHINE_MEMX                     (1)
#define MICROPY_PY_MACHINE_RESET                    (1)
#define MICROPY_PY_MACHINE_DISABLE_IRQ_ENABLE_IRQ   (1)
#define MICROPY_PY_MACHINE_BARE_METAL_FUNCS         (0)
#define MICROPY_PY_MACHINE_SIGNAL                   (1)
#define MICROPY_PY_MACHINE_PIN_MAKE_NEW             mp_pin_make_new
#define MICROPY_PY_MACHINE_SOFTSPI                  (1)
#define MICROPY_PY_MACHINE_I2C                      (1)
#define MICROPY_PY_MACHINE_I2C_TRANSFER_WRITE1      (1)

#define MICROPY_MACHINE_MEM_GET_READ_ADDR           neo_mem_get_read_addr
#define MICROPY_MACHINE_MEM_GET_WRITE_ADDR          neo_mem_get_write_addr

extern const struct _mp_obj_type_t machine_timer_type;
extern const struct _mp_obj_fun_builtin_var_t neo_machine_freq_obj;
extern const struct _mp_obj_fun_builtin_fixed_t neo_machine_unique_id_obj;

#define MICROPY_PY_MACHINE_EXTRA_GLOBALS \
    { MP_ROM_QSTR(MP_QSTR_freq), MP_ROM_PTR(&neo_machine_freq_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_unique_id), MP_ROM_PTR(&neo_machine_unique_id_obj) }, \
    { MP_ROM_QSTR(MP_QSTR_RTC), MP_ROM_PTR(&machine_rtc_type) }, \
    { MP_ROM_QSTR(MP_QSTR_Pin), MP_ROM_PTR(&machine_pin_type) }, \
    { MP_ROM_QSTR(MP_QSTR_Timer), MP_ROM_PTR(&machine_timer_type) },

#define MICROPY_HW_BOARD_NAME               "AIM-65 NEO"
#define MICROPY_HW_MCU_NAME                 "W65C816S"

#endif // MICROPY_INCLUDED_AIM65NEO_MPCONFIGPORT_H
