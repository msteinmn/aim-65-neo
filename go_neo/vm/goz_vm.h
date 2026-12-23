#ifndef GOZ_VM_H
#define GOZ_VM_H

#include <stdint.h>
#include <stddef.h>
#include "goz_os.h"

#define GOZ_MAX_FRAMES  128
#define GOZ_FRAME_SIZE  256
#define GOZ_MAX_CONSTS  256
#define GOZ_MAX_FUNCS   128
#define GOZ_MAX_GOROUTINES 8
#define GOZ_FRAMES_PER_G   16
#define GOZ_MAX_CHANS      16
#define GOZ_CHAN_MAX_CAP   32
#define GOZ_MAX_DEFERS     32
#define GOZ_DEFER_MAX_ARGS 6

/* BiBOP Heap: 8 pages x 4096 bytes = 32 KB (handles 0x1000..0x8FFF) */
#define GOZ_HEAP_PAGES      64
#define GOZ_HEAP_PAGE_SIZE  4096U
#define GOZ_HEAP_BASE_OFF   0x1000UL
#define GOZ_HEAP_SIZE       ((uint32_t)GOZ_HEAP_PAGES * GOZ_HEAP_PAGE_SIZE)

enum {
    OP_HALT           = 0x00,
    OP_LOAD_I16       = 0x01,
    OP_LOAD_CONST     = 0x02,
    OP_MOV32          = 0x03,
    OP_JMP            = 0x10,
    OP_JZ             = 0x11,
    OP_JNZ            = 0x12,
    OP_ADD_I32        = 0x20,
    OP_SUB_I32        = 0x21,
    OP_MUL_I32        = 0x22,
    OP_DIV_I32        = 0x23,
    OP_MOD_I32        = 0x24,
    OP_NEG_I32        = 0x25,
    OP_CMP_LT_I32     = 0x26,
    OP_CMP_LE_I32     = 0x27,
    OP_CMP_EQ_I32     = 0x28,
    OP_CMP_NE_I32     = 0x29,
    OP_CMP_GT_I32     = 0x2A,
    OP_CMP_GE_I32     = 0x2B,
    OP_ADD_F32        = 0x30,
    OP_SUB_F32        = 0x31,
    OP_MUL_F32        = 0x32,
    OP_DIV_F32        = 0x33,
    OP_NEG_F32        = 0x34,
    OP_CMP_LT_F32     = 0x35,
    OP_CMP_LE_F32     = 0x36,
    OP_CMP_EQ_F32     = 0x37,
    OP_CMP_NE_F32     = 0x38,
    OP_CMP_GT_F32     = 0x39,
    OP_CMP_GE_F32     = 0x3A,
    OP_I32_TO_F32     = 0x3B,
    OP_F32_TO_I32     = 0x3C,
    OP_CALL           = 0x40,
    OP_RET            = 0x41,
    OP_PRINT_I32      = 0x50,
    OP_PRINT_F32      = 0x51,
    OP_PRINT_BOOL     = 0x52,
    OP_PRINT_SPACE    = 0x53,
    OP_PRINT_NL       = 0x54,
    OP_ALLOC          = 0x60,
    OP_LOAD32         = 0x61,
    OP_STORE32        = 0x62,
    OP_LOAD8          = 0x63,
    OP_STORE8         = 0x64,
    OP_FIELD_ADDR     = 0x65,
    OP_INDEX_ADDR1    = 0x66,
    OP_INDEX_ADDR4    = 0x67,
    OP_SLICE_FROM_ARR = 0x68,
    OP_LEN            = 0x69,
    OP_LOAD_STR       = 0x6A,
    OP_STR_TO_BYTES   = 0x6B,
    OP_BYTES_TO_STR   = 0x6C,
    OP_PRINT_STR      = 0x6D,
    OP_MAKE_CHAN      = 0x70,
    OP_GO             = 0x71,
    OP_CHAN_SEND      = 0x72,
    OP_CHAN_RECV      = 0x73,
    OP_MAKE_MAP       = 0x74,
    OP_MAP_SET        = 0x75,
    OP_MAP_GET        = 0x76,
    OP_MAP_GET_OK     = 0x77,
    OP_MAP_DELETE     = 0x78,
    OP_MAKE_CLOSURE   = 0x79,
    OP_CALL_CLOSURE   = 0x7A,
    OP_MAKE_IFACE     = 0x7B,
    OP_CALL_IFACE     = 0x7C,
    OP_TYPE_ASSERT    = 0x7D,
    OP_TYPE_ASSERT_OK = 0x7E,
    OP_GO_EXIT        = 0x7F,
    OP_DEFER          = 0x80,
    OP_RUN_DEFERS     = 0x81,
    OP_PANIC          = 0x82,
    OP_RECOVER        = 0x83,
    OP_UNWIND         = 0x84,
    OP_YIELD          = 0x85,
    OP_MAKE_SLICE     = 0x86,
    OP_SUBSLICE       = 0x87,
    OP_SUBSLICE_LO    = 0x88,
    OP_LOAD_EOF       = 0x89,
    OP_OS_READ_FILE   = 0x90,
    OP_OS_WRITE_FILE  = 0x91,
    OP_OS_OPEN_FILE   = 0x92,
    OP_OS_FILE_READ   = 0x93,
    OP_OS_FILE_WRITE  = 0x94,
    OP_OS_FILE_CLOSE  = 0x95,
    OP_OS_REMOVE      = 0x96,
    OP_OS_RENAME      = 0x97,
    OP_OS_MKDIR       = 0x98,
    OP_OS_CHDIR       = 0x99,
    OP_OS_GETWD       = 0x9A
};

#ifdef GOZ_TARGET_FUZIX
#define GOZ_MAX_FILES     8
#else
#define GOZ_MAX_FILES     4
#endif
#define NEO_FLAG_WRONLY   0x01U
#define NEO_FLAG_RDWR     0x02U
#define NEO_FLAG_CREATE   0x04U
#define NEO_FLAG_TRUNC    0x08U
#define NEO_FLAG_APPEND   0x10U

typedef struct {
    uint16_t slot_size; /* 0 = free page, else 16, 32, 64, 128, 256, 512 */
    uint16_t num_slots;
    uint8_t  used[32];  /* 1 bit per slot (max 256 slots/page) */
    uint8_t  mark[32];  /* 1 bit per slot for Mark-and-Sweep GC */
} bibop_page_t;

typedef struct {
    uint8_t        tag;
    uint16_t       len;
    const uint8_t *payload;
} goz_const_t;

typedef struct {
    uint16_t code_offset;
    uint8_t  frame_bytes;
    uint8_t  param_count;
    uint64_t ptr_mask;
    uint16_t name_const_id;
} goz_func_t;


typedef enum {
    G_DEAD     = 0,
    G_RUNNABLE = 1,
    G_BLOCKED  = 2
} goz_gstate_t;

typedef struct {
    uint8_t  active;
    uint8_t  gid;
    uint16_t frame_off;
    uint8_t  kind;
    uint32_t target;
    uint8_t  argc;
    uint32_t args[GOZ_DEFER_MAX_ARGS];
} goz_defer_t;

typedef struct {
    uint8_t  state;
    uint16_t frame_off; /* byte offset from frame_base (0x0000..0x7F00) */
    uint16_t ip;        /* absolute IP in bytecode bank (or offset on host) */
    uint8_t  panicking;
    uint32_t panic_val;
} goz_goroutine_t;

typedef struct {
    uint16_t cap;
    uint16_t count, head, tail;
    uint32_t buf[GOZ_CHAN_MAX_CAP];
    uint8_t  send_cnt, send_head, send_tail;
    uint8_t  send_gid[GOZ_MAX_GOROUTINES];
    uint32_t send_val[GOZ_MAX_GOROUTINES];
    uint8_t  recv_cnt, recv_head, recv_tail;
    uint8_t  recv_gid[GOZ_MAX_GOROUTINES];
    uint8_t  recv_dst[GOZ_MAX_GOROUTINES];
} goz_chan_t;

typedef struct goz_vm_s {
    uint16_t       entry_func_id;
    uint16_t       const_count;
    uint16_t       func_count;
    uint16_t       code_size;
    goz_const_t    consts[GOZ_MAX_CONSTS];
    goz_func_t     funcs[GOZ_MAX_FUNCS];
    const uint8_t *code;
    uint8_t       *frame_base;
    uint8_t       *heap_mem;
    bibop_page_t   pages[GOZ_HEAP_PAGES];
    uint16_t       gc_count;
    goz_goroutine_t gs[GOZ_MAX_GOROUTINES];
    uint8_t        cur_g;
    goz_chan_t     chans[GOZ_MAX_CHANS];
    uint8_t        chan_count;
    goz_defer_t    defers[GOZ_MAX_DEFERS];
    uint8_t        defer_top;
    void          *files[GOZ_MAX_FILES];
    uint32_t       eof_err_handle;
    uint8_t        use_bank_map;
    uint8_t        code_phys_bank;
    uint16_t       code_bank_off;
    uint8_t        frame_phys_bank;
    uint8_t        heap_phys_bank[4];
    uint8_t        force_c;
    uint8_t        trace;
} goz_vm_t;

static inline uint8_t *goz_heap_ptr_off(goz_vm_t *vm, uint32_t off) {
#ifdef GOZ_TARGET_FUZIX
    uint8_t bidx = (uint8_t)((off >> 16) & 3U);
    uint32_t addr = ((uint32_t)vm->heap_phys_bank[bidx] << 16) | (off & 0xFFFFUL);
    return (uint8_t *)(uintptr_t)addr;
#else
    return vm->heap_mem + off;
#endif
}

static inline uint8_t *goz_heap_ptr(goz_vm_t *vm, uint32_t h) {
    return goz_heap_ptr_off(vm, h - GOZ_HEAP_BASE_OFF);
}

#define GOZ_FUZIX_FRAME_BASE 0x1000U
static inline uint8_t *goz_frame_ptr(goz_vm_t *vm, uint16_t foff) {
#ifdef GOZ_TARGET_FUZIX
    uint32_t addr = ((uint32_t)vm->frame_phys_bank << 16) | (uint32_t)(GOZ_FUZIX_FRAME_BASE + foff);
    return (uint8_t *)(uintptr_t)addr;
#else
    return vm->frame_base + foff;
#endif
}

static inline const uint8_t *goz_code_ptr(const goz_vm_t *vm, uint16_t ip) {
#ifdef GOZ_TARGET_FUZIX
    uint32_t addr = ((uint32_t)vm->code_phys_bank << 16) | (uint32_t)(uint16_t)(vm->code_bank_off + ip);
    return (const uint8_t *)(uintptr_t)addr;
#else
    return vm->code + ip;
#endif
}

int  goz_vm_load(goz_vm_t *vm, const uint8_t *buf, size_t len);
void goz_vm_set_banks(goz_vm_t *vm, uint8_t code_bank, uint8_t frame_bank,
                      const uint8_t heap_banks[4]);
int  goz_vm_run(goz_vm_t *vm);

#endif /* GOZ_VM_H */
