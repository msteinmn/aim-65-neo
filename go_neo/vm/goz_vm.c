#include "goz_vm.h"
#include "maps.h"
#include "neo_math_bridge.h"

#include <stdio.h>
#include <string.h>

#ifdef AIM65_NEO
#define GOZ_DEFAULT_HEAP_BASE  ((uint8_t *)0x080000UL)
#else
static uint8_t g_goz_heap_mem[GOZ_HEAP_SIZE];
#define GOZ_DEFAULT_HEAP_BASE  g_goz_heap_mem
#endif

#if defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
#define GOZ_DEFAULT_FRAME_BASE ((uint8_t *)0x002000UL)
#else
static uint8_t g_host_frame_cache[GOZ_MAX_FRAMES * GOZ_FRAME_SIZE];
#define GOZ_DEFAULT_FRAME_BASE g_host_frame_cache
#endif

static goz_vm_t *g_active_vm = NULL;

static inline uint16_t rd_u16(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}
static inline uint32_t rd_u32(const uint8_t *p) {
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}
static inline void wr_u16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)(v >> 8);
}
static inline void wr_u32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)((v >> 8) & 0xFF);
    p[2] = (uint8_t)((v >> 16) & 0xFF);
    p[3] = (uint8_t)((v >> 24) & 0xFF);
}

static inline int32_t get_i32(const uint8_t *f, uint8_t s) { return (int32_t)rd_u32(f + s); }
static inline void set_i32(uint8_t *f, uint8_t s, int32_t v) { wr_u32(f + s, (uint32_t)v); }
static inline uint32_t get_u32(const uint8_t *f, uint8_t s) { return rd_u32(f + s); }
static inline void set_u32(uint8_t *f, uint8_t s, uint32_t v) { wr_u32(f + s, v); }

static inline float get_f32(const uint8_t *f, uint8_t s) {
    uint32_t bits = rd_u32(f + s);
    float v;
    memcpy(&v, &bits, 4);
    return v;
}
static inline void set_f32(uint8_t *f, uint8_t s, float v) {
    uint32_t bits;
    memcpy(&bits, &v, 4);
    wr_u32(f + s, bits);
}

/* =========================================================================
 * BiBOP Heap & Precise Mark-and-Sweep GC
 * ========================================================================= */
static inline uint8_t *heap_ptr(goz_vm_t *vm, uint32_t h) {
    return vm->heap_mem + (h - GOZ_HEAP_BASE_OFF);
}

static uint16_t size_class_for(uint16_t sz) {
    if (sz <= 16)  return 16;
    if (sz <= 32)  return 32;
    if (sz <= 64)  return 64;
    if (sz <= 128) return 128;
    if (sz <= 256) return 256;
    return 512;
}

static void gc_mark_handle(goz_vm_t *vm, uint32_t h) {
    if (h < GOZ_HEAP_BASE_OFF || h >= GOZ_HEAP_BASE_OFF + GOZ_HEAP_SIZE) {
        return;
    }
    uint32_t off = h - GOZ_HEAP_BASE_OFF;
    uint16_t pg = (uint16_t)(off / GOZ_HEAP_PAGE_SIZE);
    bibop_page_t *p = &vm->pages[pg];
    if (p->slot_size == 0) return;

    uint16_t slot = (uint16_t)((off % GOZ_HEAP_PAGE_SIZE) / p->slot_size);
    if (p->mark[slot >> 3] & (uint8_t)(1U << (slot & 7))) {
        return; /* already marked */
    }
    p->mark[slot >> 3] |= (uint8_t)(1U << (slot & 7));

    /* Trace potential interior handles (slice/string data_ptr, iface payload, closure freevars) */
    if (p->slot_size <= 64) {
        const uint8_t *blk = vm->heap_mem + (uint32_t)pg * GOZ_HEAP_PAGE_SIZE + (uint32_t)slot * p->slot_size;
        for (uint16_t w = 0; w < p->slot_size; w += 4) {
            uint32_t child = rd_u32(blk + w);
            if (child >= GOZ_HEAP_BASE_OFF && child < GOZ_HEAP_BASE_OFF + GOZ_HEAP_SIZE) {
                gc_mark_handle(vm, child);
            }
        }
    }
}

static void goz_gc(goz_vm_t *vm, uint16_t top_frame_idx) {
    /* 1. Clear mark bitmaps */
    for (uint16_t pg = 0; pg < GOZ_HEAP_PAGES; pg++) {
        memset(vm->pages[pg].mark, 0, sizeof(vm->pages[pg].mark));
    }

    /* 2. Precise root scan across all live goroutines */
    vm->gs[vm->cur_g].frame_off = (uint16_t)(top_frame_idx * GOZ_FRAME_SIZE);
    for (uint8_t gi = 0; gi < GOZ_MAX_GOROUTINES; gi++) {
        if (vm->gs[gi].state == G_DEAD) continue;
        uint16_t base_fi = (uint16_t)gi * GOZ_FRAMES_PER_G;
        uint16_t top_fi  = vm->gs[gi].frame_off / GOZ_FRAME_SIZE;
        for (uint16_t fi = base_fi; fi <= top_fi; fi++) {
            const uint8_t *f = vm->frame_base + ((size_t)fi * GOZ_FRAME_SIZE);
            uint16_t fid = rd_u16(f + 6);
            if (fid >= vm->func_count) continue;
            uint64_t mask = vm->funcs[fid].ptr_mask;
            for (uint8_t bit = 0; mask != 0 && bit < 60; bit++, mask >>= 1) {
                if (mask & 1ULL) {
                    uint32_t h = rd_u32(f + 0x10 + (bit * 4));
                    if (h != 0) {
                        gc_mark_handle(vm, h);
                    }
                }
            }
        }
    }

    /* 3. Sweep unmarked slots */
    for (uint16_t pg = 0; pg < GOZ_HEAP_PAGES; pg++) {
        bibop_page_t *p = &vm->pages[pg];
        if (p->slot_size == 0) continue;
        uint8_t any_live = 0;
        for (uint8_t i = 0; i < 32; i++) {
            p->used[i] &= p->mark[i];
            any_live |= p->used[i];
        }
        if (!any_live) {
            p->slot_size = 0;
            p->num_slots = 0;
        }
    }
    vm->gc_count++;
}

static uint32_t bibop_try_alloc(goz_vm_t *vm, uint16_t cls) {
    /* First try existing page of matching size class */
    for (uint16_t pg = 0; pg < GOZ_HEAP_PAGES; pg++) {
        bibop_page_t *p = &vm->pages[pg];
        if (p->slot_size != cls) continue;
        for (uint16_t s = 0; s < p->num_slots; s++) {
            uint8_t mask = (uint8_t)(1U << (s & 7));
            if (!(p->used[s >> 3] & mask)) {
                p->used[s >> 3] |= mask;
                uint32_t off = (uint32_t)pg * GOZ_HEAP_PAGE_SIZE + (uint32_t)s * cls;
                memset(vm->heap_mem + off, 0, cls);
                return GOZ_HEAP_BASE_OFF + off;
            }
        }
    }
    /* Claim a free page */
    for (uint16_t pg = 0; pg < GOZ_HEAP_PAGES; pg++) {
        bibop_page_t *p = &vm->pages[pg];
        if (p->slot_size != 0) continue;
        p->slot_size = cls;
        p->num_slots = (uint16_t)(GOZ_HEAP_PAGE_SIZE / cls);
        memset(p->used, 0, sizeof(p->used));
        p->used[0] = 1;
        uint32_t off = (uint32_t)pg * GOZ_HEAP_PAGE_SIZE;
        memset(vm->heap_mem + off, 0, cls);
        return GOZ_HEAP_BASE_OFF + off;
    }
    return 0;
}

static uint32_t goz_heap_alloc(goz_vm_t *vm, uint16_t sz, uint16_t top_frame_idx) {
    uint16_t cls = size_class_for(sz);
    uint32_t h = bibop_try_alloc(vm, cls);
    if (h != 0) return h;
    goz_gc(vm, top_frame_idx);
    return bibop_try_alloc(vm, cls);
}

static void print_i32(int32_t v) {
    char buf[12];
    int pos = 0;
    uint32_t u;
    if (v < 0) {
        putchar('-');
        u = (uint32_t)(-(v + 1)) + 1U;
    } else {
        u = (uint32_t)v;
    }
    if (u == 0) {
        putchar('0');
        return;
    }
    while (u > 0) {
        buf[pos++] = (char)('0' + (u % 10U));
        u /= 10U;
    }
    while (pos > 0) {
        putchar(buf[--pos]);
    }
}

static void exec_slow_op(goz_vm_t *vm, uint8_t *f, uint16_t sp,
                         uint8_t op, uint8_t ra, uint8_t rb, uint8_t rc) {
    switch (op) {
    case OP_PRINT_I32:
        print_i32(get_i32(f, ra));
        break;
    case OP_PRINT_F32:
        printf("%g", (double)get_f32(f, ra));
        break;
    case OP_PRINT_BOOL:
        printf("%s", get_i32(f, ra) ? "true" : "false");
        break;
    case OP_PRINT_SPACE:
        putchar(' ');
        break;
    case OP_PRINT_NL:
        putchar('\n');
        break;
    case OP_ALLOC: {
        uint16_t sz = (uint16_t)rb | ((uint16_t)rc << 8);
        set_u32(f, ra, goz_heap_alloc(vm, sz, sp));
        break;
    }
    case OP_LOAD32:
        set_u32(f, ra, rd_u32(heap_ptr(vm, get_u32(f, rb))));
        break;
    case OP_STORE32:
        wr_u32(heap_ptr(vm, get_u32(f, ra)), get_u32(f, rb));
        break;
    case OP_LOAD8:
        set_u32(f, ra, (uint32_t)(*heap_ptr(vm, get_u32(f, rb))));
        break;
    case OP_STORE8:
        *heap_ptr(vm, get_u32(f, ra)) = (uint8_t)get_u32(f, rb);
        break;
    case OP_FIELD_ADDR:
        set_u32(f, ra, get_u32(f, rb) + (uint32_t)rc);
        break;
    case OP_INDEX_ADDR1:
        set_u32(f, ra, get_u32(f, rb) + (uint32_t)get_i32(f, rc));
        break;
    case OP_INDEX_ADDR4:
        set_u32(f, ra, get_u32(f, rb) + (uint32_t)(get_i32(f, rc) * 4));
        break;
    case OP_SLICE_FROM_ARR: {
        uint32_t hdr = goz_heap_alloc(vm, 12, sp);
        uint8_t *p = heap_ptr(vm, hdr);
        wr_u32(p + 0, get_u32(f, rb));
        wr_u32(p + 4, (uint32_t)rc);
        wr_u32(p + 8, (uint32_t)rc);
        set_u32(f, ra, hdr);
        break;
    }
    case OP_LEN: {
        uint32_t h = get_u32(f, rb);
        if (h & GOZ_MAP_HANDLE_BIT) {
            set_u32(f, ra, goz_map_len(h));
        } else {
            set_u32(f, ra, rd_u32(heap_ptr(vm, h) + 4));
        }
        break;
    }
    case OP_MAKE_MAP:
        set_u32(f, ra, goz_map_make(rb));
        break;
    case OP_MAP_SET:
        goz_map_set(vm, get_u32(f, ra), get_u32(f, rb), get_u32(f, rc));
        break;
    case OP_MAP_GET:
        set_u32(f, ra, goz_map_get(vm, get_u32(f, rb), get_u32(f, rc), NULL));
        break;
    case OP_MAP_GET_OK: {
        uint8_t ok = 0;
        uint32_t val = goz_map_get(vm, get_u32(f, rb), get_u32(f, rc), &ok);
        uint32_t tup = goz_heap_alloc(vm, 8, sp);
        uint8_t *tp = heap_ptr(vm, tup);
        wr_u32(tp + 0, val);
        wr_u32(tp + 4, (uint32_t)ok);
        set_u32(f, ra, tup);
        break;
    }
    case OP_MAP_DELETE:
        goz_map_delete(vm, get_u32(f, ra), get_u32(f, rb));
        break;
    case OP_LOAD_STR: {
        uint16_t cid = (uint16_t)rb | ((uint16_t)rc << 8);
        uint16_t slen = vm->consts[cid].len;
        uint32_t data_h = goz_heap_alloc(vm, slen ? slen : 1, sp);
        if (slen) memcpy(heap_ptr(vm, data_h), vm->consts[cid].payload, slen);
        uint32_t hdr_h = goz_heap_alloc(vm, 12, sp);
        uint8_t *p = heap_ptr(vm, hdr_h);
        wr_u32(p + 0, data_h);
        wr_u32(p + 4, (uint32_t)slen);
        set_u32(f, ra, hdr_h);
        break;
    }
    case OP_STR_TO_BYTES:
    case OP_BYTES_TO_STR: {
        uint8_t *sh = heap_ptr(vm, get_u32(f, rb));
        uint32_t src_data = rd_u32(sh + 0);
        uint16_t slen = (uint16_t)rd_u32(sh + 4);
        uint32_t dst_data = goz_heap_alloc(vm, slen ? slen : 1, sp);
        if (slen) memcpy(heap_ptr(vm, dst_data), heap_ptr(vm, src_data), slen);
        uint32_t dst_hdr = goz_heap_alloc(vm, 12, sp);
        uint8_t *dh = heap_ptr(vm, dst_hdr);
        wr_u32(dh + 0, dst_data);
        wr_u32(dh + 4, (uint32_t)slen);
        wr_u32(dh + 8, (uint32_t)slen);
        set_u32(f, ra, dst_hdr);
        break;
    }
    case OP_PRINT_STR: {
        uint8_t *sh = heap_ptr(vm, get_u32(f, ra));
        uint32_t data_h = rd_u32(sh + 0);
        uint16_t slen = (uint16_t)rd_u32(sh + 4);
        const uint8_t *bytes = heap_ptr(vm, data_h);
        for (uint16_t i = 0; i < slen; i++) {
            putchar((int)bytes[i]);
        }
        break;
    }
    default:
        break;
    }
}


/* =========================================================================
 * Phase 5: Cooperative Goroutine Scheduler & Channels
 * ========================================================================= */
#if defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
#if defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
static void goz_preempt_set_enabled(uint8_t on) {
    volatile uint8_t  *via_ifr = (volatile uint8_t  *)0x00A80DUL;
    volatile uint8_t  *via_ier = (volatile uint8_t  *)0x00A80EUL;
    volatile uint16_t *pflag   = (volatile uint16_t *)0x00B000UL;
    if (on) {
        *via_ifr = 0x40U;
        *via_ier = 0xC0U; /* Enable Timer 1 IRQ */
    } else {
        *via_ier = 0x40U; /* Mask Timer 1 IRQ */
        *via_ifr = 0x40U;
        *pflag   = 0;
    }
}
#else
static void goz_preempt_set_enabled(uint8_t on) { (void)on; }
#endif

static int sched_pick_next(goz_vm_t *vm) {
    for (uint8_t i = 1; i <= GOZ_MAX_GOROUTINES; i++) {
        uint8_t cand = (uint8_t)((vm->cur_g + i) % GOZ_MAX_GOROUTINES);
        if (vm->gs[cand].state == G_RUNNABLE) {
            vm->cur_g = cand;
            return 0;
        }
    }
    return -1; /* deadlock */
}

static int pop_and_invoke_defer(goz_vm_t *vm, uint16_t *frame_off_io, uint16_t *ip_io,
                                uint16_t code_base, uint16_t ret_ip) {
    int found = -1;
    for (int i = (int)vm->defer_top - 1; i >= 0; i--) {
        if (vm->defers[i].active &&
            vm->defers[i].gid == vm->cur_g &&
            vm->defers[i].frame_off == *frame_off_io) {
            found = i;
            break;
        }
    }
    if (found < 0) return 0;
    goz_defer_t rec = vm->defers[found];
    vm->defers[found].active = 0;
    while (vm->defer_top > 0 && !vm->defers[vm->defer_top - 1].active) {
        vm->defer_top--;
    }

    uint16_t new_foff = (uint16_t)(*frame_off_io + GOZ_FRAME_SIZE);
    uint8_t *nf = vm->frame_base + new_foff;
    memset(nf, 0, GOZ_FRAME_SIZE);
    wr_u16(nf + 0, ret_ip);
    nf[3] = 0; /* void return */

    uint16_t fid = 0;
    uint8_t arg_off = 0;
    if (rec.kind == 0) {
        fid = (uint16_t)rec.target;
    } else {
        const uint8_t *cp = heap_ptr(vm, rec.target);
        fid = (uint16_t)rd_u32(cp + 0);
        uint8_t nfree = (uint8_t)rd_u32(cp + 4);
        for (uint8_t i = 0; i < nfree; i++) {
            wr_u32(nf + 0x10 + (i * 4), rd_u32(cp + 8U + (uint16_t)i * 4U));
        }
        arg_off = nfree;
    }
    wr_u16(nf + 6, fid);
    for (uint8_t i = 0; i < rec.argc; i++) {
        wr_u32(nf + 0x10 + ((arg_off + i) * 4), rec.args[i]);
    }
    *frame_off_io = new_foff;
    *ip_io = (uint16_t)(code_base + vm->funcs[fid].code_offset);
    vm->gs[vm->cur_g].frame_off = *frame_off_io;
    vm->gs[vm->cur_g].ip = *ip_io;
    return 1;
}

static int goz_sched_op(goz_vm_t *vm, uint8_t op, uint8_t ra, uint8_t rb, uint8_t rc,
                        uint16_t *frame_off_io, uint16_t *ip_io, uint16_t code_base) {
    uint8_t *f = vm->frame_base + *frame_off_io;
    vm->gs[vm->cur_g].frame_off = *frame_off_io;
    vm->gs[vm->cur_g].ip = *ip_io;

    switch (op) {
    case OP_MAKE_CHAN: {
        if (vm->chan_count >= GOZ_MAX_CHANS) return -1;
        uint8_t idx = vm->chan_count++;
        goz_chan_t *ch = &vm->chans[idx];
        memset(ch, 0, sizeof(*ch));
        int32_t cap = get_i32(f, rb);
        if (cap < 0) cap = 0;
        if (cap > GOZ_CHAN_MAX_CAP) cap = GOZ_CHAN_MAX_CAP;
        ch->cap = (uint16_t)cap;
        set_u32(f, ra, 0x80000000UL | (uint32_t)idx);
        return 0;
    }
    case OP_GO: {
        uint8_t argc = ra;
        uint16_t fid = (uint16_t)rb | ((uint16_t)rc << 8);
        uint16_t arg_ip_off = (uint16_t)(*ip_io - code_base);
        int ng = -1;
        for (uint8_t i = 0; i < GOZ_MAX_GOROUTINES; i++) {
            if (vm->gs[i].state == G_DEAD) { ng = i; break; }
        }
        if (ng < 0) return -1;
        uint16_t base_off = (uint16_t)ng * GOZ_FRAMES_PER_G * GOZ_FRAME_SIZE;
        uint8_t *nf = vm->frame_base + base_off;
        memset(nf, 0, GOZ_FRAME_SIZE);
        wr_u16(nf + 6, fid);
        for (uint8_t i = 0; i < argc; i++) {
            uint8_t arg_slot = vm->code[arg_ip_off + i];
            memcpy(nf + 0x10 + (i * 4), f + arg_slot, 4);
        }
        vm->gs[ng].state = G_RUNNABLE;
        vm->gs[ng].frame_off = base_off;
        goz_preempt_set_enabled(1);
        vm->gs[ng].ip = (uint16_t)(code_base + vm->funcs[fid].code_offset);
        *ip_io = (uint16_t)(*ip_io + argc);
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_CHAN_SEND: {
        uint8_t idx = (uint8_t)(get_u32(f, ra) & 0x7FFFFFFFUL);
        uint32_t val = get_u32(f, rb);
        goz_chan_t *ch = &vm->chans[idx];
        if (ch->recv_cnt > 0) {
            uint8_t rg = ch->recv_gid[ch->recv_head];
            uint8_t dst = ch->recv_dst[ch->recv_head];
            ch->recv_head = (uint8_t)((ch->recv_head + 1) % GOZ_MAX_GOROUTINES);
            ch->recv_cnt--;
            uint8_t *rf = vm->frame_base + vm->gs[rg].frame_off;
            set_u32(rf, dst, val);
            vm->gs[rg].state = G_RUNNABLE;
            return 0;
        }
        if (ch->count < ch->cap) {
            ch->buf[ch->tail] = val;
            ch->tail = (uint16_t)((ch->tail + 1) % ch->cap);
            ch->count++;
            return 0;
        }
        /* Block current goroutine */
        ch->send_gid[ch->send_tail] = vm->cur_g;
        ch->send_val[ch->send_tail] = val;
        ch->send_tail = (uint8_t)((ch->send_tail + 1) % GOZ_MAX_GOROUTINES);
        ch->send_cnt++;
        vm->gs[vm->cur_g].state = G_BLOCKED;
        if (sched_pick_next(vm) != 0) return -1;
        *frame_off_io = vm->gs[vm->cur_g].frame_off;
        *ip_io = vm->gs[vm->cur_g].ip;
        return 0;
    }
    case OP_CHAN_RECV: {
        uint8_t dst = ra;
        uint8_t idx = (uint8_t)(get_u32(f, rb) & 0x7FFFFFFFUL);
        goz_chan_t *ch = &vm->chans[idx];
        if (ch->count > 0) {
            uint32_t val = ch->buf[ch->head];
            ch->head = (uint16_t)((ch->head + 1) % ch->cap);
            ch->count--;
            set_u32(f, dst, val);
            if (ch->send_cnt > 0) {
                uint8_t sg = ch->send_gid[ch->send_head];
                uint32_t sval = ch->send_val[ch->send_head];
                ch->send_head = (uint8_t)((ch->send_head + 1) % GOZ_MAX_GOROUTINES);
                ch->send_cnt--;
                ch->buf[ch->tail] = sval;
                ch->tail = (uint16_t)((ch->tail + 1) % ch->cap);
                ch->count++;
                vm->gs[sg].state = G_RUNNABLE;
            }
            return 0;
        }
        if (ch->send_cnt > 0) {
            uint8_t sg = ch->send_gid[ch->send_head];
            uint32_t sval = ch->send_val[ch->send_head];
            ch->send_head = (uint8_t)((ch->send_head + 1) % GOZ_MAX_GOROUTINES);
            ch->send_cnt--;
            set_u32(f, dst, sval);
            vm->gs[sg].state = G_RUNNABLE;
            return 0;
        }
        /* Block current goroutine */
        ch->recv_gid[ch->recv_tail] = vm->cur_g;
        ch->recv_dst[ch->recv_tail] = dst;
        ch->recv_tail = (uint8_t)((ch->recv_tail + 1) % GOZ_MAX_GOROUTINES);
        ch->recv_cnt++;
        vm->gs[vm->cur_g].state = G_BLOCKED;
        if (sched_pick_next(vm) != 0) return -1;
        *frame_off_io = vm->gs[vm->cur_g].frame_off;
        *ip_io = vm->gs[vm->cur_g].ip;
        return 0;
    }
    case OP_YIELD: {
        uint8_t prev = vm->cur_g;
        vm->gs[prev].frame_off = *frame_off_io;
        vm->gs[prev].ip        = *ip_io;
        sched_pick_next(vm);
        if (vm->cur_g != prev) {
            *frame_off_io = vm->gs[vm->cur_g].frame_off;
            *ip_io        = vm->gs[vm->cur_g].ip;
        }
        return 0;
    }
    case OP_GO_EXIT: {
        vm->gs[vm->cur_g].state = G_DEAD;
        if (sched_pick_next(vm) != 0) return 1; /* no more goroutines */
        uint8_t alive = 0;
        for (uint8_t i = 0; i < GOZ_MAX_GOROUTINES; i++) {
            if (vm->gs[i].state != G_DEAD) alive++;
        }
        if (alive <= 1) goz_preempt_set_enabled(0);
        *frame_off_io = vm->gs[vm->cur_g].frame_off;
        *ip_io = vm->gs[vm->cur_g].ip;
        return 0;
    }
    case OP_MAKE_CLOSURE: {
        uint8_t dst = ra;
        uint16_t fid = (uint16_t)rb | ((uint16_t)rc << 8);
        uint16_t ip_off = (uint16_t)(*ip_io - code_base);
        uint8_t nfree = vm->code[ip_off];
        uint16_t sp_idx = (uint16_t)(*frame_off_io / GOZ_FRAME_SIZE);
        uint32_t h = goz_heap_alloc(vm, (uint16_t)(8U + (uint16_t)nfree * 4U), sp_idx);
        uint8_t *cp = heap_ptr(vm, h);
        wr_u32(cp + 0, (uint32_t)fid);
        wr_u32(cp + 4, (uint32_t)nfree);
        for (uint8_t i = 0; i < nfree; i++) {
            uint8_t fv_slot = vm->code[ip_off + 1U + i];
            wr_u32(cp + 8U + (uint16_t)i * 4U, get_u32(f, fv_slot));
        }
        set_u32(f, dst, h);
        *ip_io = (uint16_t)(*ip_io + 1U + nfree);
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_CALL_CLOSURE: {
        uint8_t dst = ra;
        uint8_t clos_slot = rb;
        uint8_t argc = rc;
        uint16_t arg_ip_off = (uint16_t)(*ip_io - code_base);
        const uint8_t *cp = heap_ptr(vm, get_u32(f, clos_slot));
        uint16_t fid   = (uint16_t)rd_u32(cp + 0);
        uint8_t  nfree = (uint8_t)rd_u32(cp + 4);
        uint16_t new_foff = (uint16_t)(*frame_off_io + GOZ_FRAME_SIZE);
        uint8_t *nf = vm->frame_base + new_foff;
        memset(nf, 0, GOZ_FRAME_SIZE);
        wr_u16(nf + 0, (uint16_t)(*ip_io + argc));
        nf[3] = dst;
        wr_u16(nf + 6, fid);
        for (uint8_t i = 0; i < nfree; i++) {
            wr_u32(nf + 0x10 + (i * 4), rd_u32(cp + 8U + (uint16_t)i * 4U));
        }
        for (uint8_t i = 0; i < argc; i++) {
            uint8_t arg_slot = vm->code[arg_ip_off + i];
            memcpy(nf + 0x10 + ((nfree + i) * 4), f + arg_slot, 4);
        }
        *frame_off_io = new_foff;
        *ip_io = (uint16_t)(code_base + vm->funcs[fid].code_offset);
        vm->gs[vm->cur_g].frame_off = *frame_off_io;
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_MAKE_IFACE: {
        uint8_t dst = ra;
        uint8_t val_slot = rb;
        uint16_t ip_off = (uint16_t)(*ip_io - code_base);
        uint16_t tid = (uint16_t)rc | ((uint16_t)vm->code[ip_off] << 8);
        uint16_t sp_idx = (uint16_t)(*frame_off_io / GOZ_FRAME_SIZE);
        uint32_t h = goz_heap_alloc(vm, 8, sp_idx);
        uint8_t *ip_ptr = heap_ptr(vm, h);
        wr_u32(ip_ptr + 0, (uint32_t)tid);
        wr_u32(ip_ptr + 4, get_u32(f, val_slot));
        set_u32(f, dst, h);
        *ip_io = (uint16_t)(*ip_io + 1U);
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_DEFER: {
        uint8_t kind = ra;
        uint16_t tgt = (uint16_t)rb | ((uint16_t)rc << 8);
        uint16_t ip_off = (uint16_t)(*ip_io - code_base);
        uint8_t argc = vm->code[ip_off];
        if (vm->defer_top < GOZ_MAX_DEFERS) {
            goz_defer_t *d = &vm->defers[vm->defer_top++];
            d->active    = 1;
            d->gid       = vm->cur_g;
            d->frame_off = *frame_off_io;
            d->kind      = kind;
            d->target    = (kind == 0) ? (uint32_t)tgt : get_u32(f, (uint8_t)(tgt & 0xFFU));
            d->argc      = (argc <= GOZ_DEFER_MAX_ARGS) ? argc : GOZ_DEFER_MAX_ARGS;
            for (uint8_t i = 0; i < d->argc; i++) {
                uint8_t aslot = vm->code[ip_off + 1U + i];
                d->args[i] = get_u32(f, aslot);
            }
        }
        *ip_io = (uint16_t)(*ip_io + 1U + argc);
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_RUN_DEFERS: {
        /* Re-enter OP_RUN_DEFERS (at *ip_io - 3) until frame's defer stack is empty */
        pop_and_invoke_defer(vm, frame_off_io, ip_io, code_base, (uint16_t)(*ip_io - 3U));
        return 0;
    }
    case OP_PANIC: {
        vm->gs[vm->cur_g].panicking = 1;
        vm->gs[vm->cur_g].panic_val = get_u32(f, ra);
        *ip_io = (uint16_t)(code_base + vm->code_size - 3U); /* OP_UNWIND */
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_RECOVER: {
        if (vm->gs[vm->cur_g].panicking) {
            vm->gs[vm->cur_g].panicking = 0;
            if (ra != 0) set_u32(f, ra, vm->gs[vm->cur_g].panic_val);
            vm->gs[vm->cur_g].panic_val = 0;
        } else if (ra != 0) {
            set_u32(f, ra, 0);
        }
        return 0;
    }
    case OP_UNWIND: {
        uint16_t unwind_ip = (uint16_t)(code_base + vm->code_size - 3U);
        uint16_t base_off  = (uint16_t)vm->cur_g * GOZ_FRAMES_PER_G * GOZ_FRAME_SIZE;
        if (!vm->gs[vm->cur_g].panicking) {
            /* Recovered! Return cleanly from the panicking frame with zero result */
            if (*frame_off_io == base_off) return 1;
            uint16_t ret_ip = rd_u16(f + 0);
            uint8_t  dst    = f[3];
            *frame_off_io = (uint16_t)(*frame_off_io - GOZ_FRAME_SIZE);
            if (dst != 0) {
                wr_u32(vm->frame_base + *frame_off_io + dst, 0);
            }
            *ip_io = ret_ip;
            vm->gs[vm->cur_g].frame_off = *frame_off_io;
            vm->gs[vm->cur_g].ip = *ip_io;
            return 0;
        }
        if (pop_and_invoke_defer(vm, frame_off_io, ip_io, code_base, unwind_ip)) {
            return 0;
        }
        /* No more defers in this frame: unwind to caller */
        if (*frame_off_io == base_off) {
            return -1; /* unrecovered panic */
        }
        *frame_off_io = (uint16_t)(*frame_off_io - GOZ_FRAME_SIZE);
        *ip_io = unwind_ip;
        vm->gs[vm->cur_g].frame_off = *frame_off_io;
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_CALL_IFACE: {
        uint8_t dst = ra;
        uint8_t if_slot = rb;
        uint16_t ip_off = (uint16_t)(*ip_io - code_base);
        uint16_t mname_id = (uint16_t)rc | ((uint16_t)vm->code[ip_off] << 8);
        uint8_t argc = vm->code[ip_off + 1U];
        const uint8_t *ih = heap_ptr(vm, get_u32(f, if_slot));
        uint16_t tid = (uint16_t)rd_u32(ih + 0);
        uint32_t recv_val = rd_u32(ih + 4);
        const uint8_t *td = vm->consts[tid].payload;
        uint16_t mcnt = rd_u16(td + 0);
        uint16_t fid = 0xFFFFU;
        for (uint16_t i = 0; i < mcnt; i++) {
            if (rd_u16(td + 2U + i * 4U) == mname_id) {
                fid = rd_u16(td + 4U + i * 4U);
                break;
            }
        }
        if (fid == 0xFFFFU) return -1;
        uint16_t new_foff = (uint16_t)(*frame_off_io + GOZ_FRAME_SIZE);
        uint8_t *nf = vm->frame_base + new_foff;
        memset(nf, 0, GOZ_FRAME_SIZE);
        wr_u16(nf + 0, (uint16_t)(*ip_io + 2U + argc));
        nf[3] = dst;
        wr_u16(nf + 6, fid);
        wr_u32(nf + 0x10, recv_val);
        for (uint8_t i = 0; i < argc; i++) {
            uint8_t arg_slot = vm->code[ip_off + 2U + i];
            memcpy(nf + 0x14 + (i * 4), f + arg_slot, 4);
        }
        *frame_off_io = new_foff;
        *ip_io = (uint16_t)(code_base + vm->funcs[fid].code_offset);
        vm->gs[vm->cur_g].frame_off = *frame_off_io;
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    case OP_TYPE_ASSERT:
    case OP_TYPE_ASSERT_OK: {
        uint8_t dst = ra;
        uint8_t if_slot = rb;
        uint16_t ip_off = (uint16_t)(*ip_io - code_base);
        uint16_t want_tid = (uint16_t)rc | ((uint16_t)vm->code[ip_off] << 8);
        uint32_t raw_if = get_u32(f, if_slot);
        uint16_t got_tid = 0xFFFFU;
        uint32_t val = 0;
        if (raw_if != 0) {
            const uint8_t *ih = heap_ptr(vm, raw_if);
            got_tid = (uint16_t)rd_u32(ih + 0);
            val     = rd_u32(ih + 4);
        }
        uint8_t matched = (raw_if != 0 && got_tid == want_tid) ? 1U : 0U;
        if (op == OP_TYPE_ASSERT) {
            if (!matched) return -1;
            set_u32(f, dst, val);
        } else {
            uint16_t sp_idx = (uint16_t)(*frame_off_io / GOZ_FRAME_SIZE);
            uint32_t tup = goz_heap_alloc(vm, 8, sp_idx);
            uint8_t *tp = heap_ptr(vm, tup);
            wr_u32(tp + 0, matched ? val : 0);
            wr_u32(tp + 4, (uint32_t)matched);
            set_u32(f, dst, tup);
        }
        *ip_io = (uint16_t)(*ip_io + 1U);
        vm->gs[vm->cur_g].ip = *ip_io;
        return 0;
    }
    default:
        return 0;
    }
}

#endif /* NEO scheduler */

int goz_vm_load(goz_vm_t *vm, const uint8_t *buf, size_t len) {
    if (len < 32 || buf[0] != 'G' || buf[1] != 'O' || buf[2] != 'Z' || buf[3] != 0) {
        return -1;
    }
    memset(vm, 0, sizeof(*vm));
    vm->frame_base    = GOZ_DEFAULT_FRAME_BASE;
    vm->heap_mem      = GOZ_DEFAULT_HEAP_BASE;
    vm->entry_func_id = rd_u16(buf + 6);

    uint16_t cp_off   = rd_u16(buf + 8);
    uint16_t cp_size  = rd_u16(buf + 10);
    uint16_t ft_off   = rd_u16(buf + 12);
    uint16_t ft_count = rd_u16(buf + 14);
    uint16_t bc_off   = rd_u16(buf + 16);
    uint16_t bc_size  = rd_u16(buf + 18);

    if (ft_count > GOZ_MAX_FUNCS || (size_t)bc_off + bc_size > len) {
        return -2;
    }

    uint16_t pos = 0;
    while (pos < cp_size && vm->const_count < GOZ_MAX_CONSTS) {
        const uint8_t *ce = buf + cp_off + pos;
        uint8_t tag = ce[0];
        uint16_t clen = rd_u16(ce + 1);
        vm->consts[vm->const_count].tag     = tag;
        vm->consts[vm->const_count].len     = clen;
        vm->consts[vm->const_count].payload = ce + 3;
        vm->const_count++;
        pos += (uint16_t)(3 + clen);
    }

    vm->func_count = ft_count;
    for (uint16_t i = 0; i < ft_count; i++) {
        const uint8_t *fe = buf + ft_off + (i * 16);
        vm->funcs[i].code_offset   = rd_u16(fe + 0);
        vm->funcs[i].frame_bytes   = fe[2];
        vm->funcs[i].param_count   = fe[3];
        uint64_t lo = rd_u32(fe + 4);
        uint64_t hi = rd_u32(fe + 8);
        vm->funcs[i].ptr_mask      = lo | (hi << 32);
        vm->funcs[i].name_const_id = rd_u16(fe + 12);
    }

    vm->code      = buf + bc_off;
    vm->code_size = bc_size;
    return 0;
}

#if defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
uint16_t g_goz_code_base;
uint8_t  g_goz_code_bank;
uint16_t g_goz_entry_ip;
uint16_t g_goz_func_offsets[GOZ_MAX_FUNCS];
uint32_t g_goz_const_vals[GOZ_MAX_CONSTS];
uint16_t g_calypsi_dp;
uint8_t  g_calypsi_dbr;
uint16_t g_slow_op;
uint16_t g_slow_ra;
uint16_t g_slow_rb;
uint16_t g_slow_rc;
uint16_t g_slow_frame;
uint16_t g_ret_lo;
uint16_t g_ret_hi;
uint16_t g_sched_ip;
uint16_t g_sched_frame;
uint16_t g_sched_halt;

extern int goz_asm_run(void);

void goz_vm_sched_op(void) {
    uint16_t foff = (uint16_t)(g_sched_frame - 0x2000U);
    uint16_t ip   = g_sched_ip;
    int rc = goz_sched_op(g_active_vm, (uint8_t)g_slow_op,
                          (uint8_t)g_slow_ra, (uint8_t)g_slow_rb, (uint8_t)g_slow_rc,
                          &foff, &ip, g_goz_code_base);
    g_sched_frame = (uint16_t)(0x2000U + foff);
    g_sched_ip    = ip;
    g_sched_halt  = (rc != 0) ? 1U : 0U;
}

void goz_vm_slow_op(void) {
    uint8_t *f = (uint8_t *)(uintptr_t)g_slow_frame;
    uint16_t sp = (uint16_t)((g_slow_frame - 0x2000U) >> 8);
    exec_slow_op(g_active_vm, f, sp,
                 (uint8_t)g_slow_op, (uint8_t)g_slow_ra,
                 (uint8_t)g_slow_rb, (uint8_t)g_slow_rc);
}
#endif

#if defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
static uint16_t g_saved_irqv4 = 0;
static uint8_t  g_saved_acr_t1 = 0;
static uint8_t  g_preempt_armed = 0;

static void goz_preempt_init(void) {
    volatile uint8_t  *via_t1cl = (volatile uint8_t  *)0x00A804UL;
    volatile uint8_t  *via_t1ch = (volatile uint8_t  *)0x00A805UL;
    volatile uint8_t  *via_acr  = (volatile uint8_t  *)0x00A80BUL;
    volatile uint8_t  *via_ifr  = (volatile uint8_t  *)0x00A80DUL;
    volatile uint8_t  *via_ier  = (volatile uint8_t  *)0x00A80EUL;
    volatile uint16_t *irqv4    = (volatile uint16_t *)0x00A400UL;
    volatile uint16_t *pflag    = (volatile uint16_t *)0x00B000UL;
    volatile uint8_t  *stub     = (volatile uint8_t  *)0x00B002UL;
    volatile uint16_t *saved_v4 = (volatile uint16_t *)0x00B030UL;

    /* Bank $00 Native/Emu-safe ISR stub at $00:B002 (40 bytes: $B002..$B029) */
    static const uint8_t t1_isr_stub[] = {
        0x08,                         /* 00: PHP */
        0xE2, 0x20,                   /* 01: SEP #$20 (8-bit A, preserves B & 16-bit X/Y) */
        0x48,                         /* 03: PHA */
        0xAF, 0x0D, 0xA8, 0x00,       /* 04: LDA long:$00A80D (IFR) */
        0x29, 0x40,                   /* 08: AND #$40 (Timer 1) */
        0xF0, 0x0D,                   /* 10: BEQ chain (+13 -> 25) */
        0xAF, 0x04, 0xA8, 0x00,       /* 12: LDA long:$00A804 (read T1CL -> clear T1 IRQ) */
        0xA9, 0x01,                   /* 16: LDA #$01 */
        0x8F, 0x00, 0xB0, 0x00,       /* 18: STA long:$00B000 (g_preempt_flag) */
        0x68,                         /* 22: PLA */
        0x28,                         /* 23: PLP */
        0x40,                         /* 24: RTI */
        /* chain (25): if saved_v4 == 0, RTI safely; else JMP (saved_v4) */
        0xAF, 0x30, 0xB0, 0x00,       /* 25: LDA long:$00B030 */
        0x0F, 0x31, 0xB0, 0x00,       /* 29: ORA long:$00B031 */
        0xF0, 0xF3,                   /* 33: BEQ -> PLA/PLP/RTI (-13 -> 22) */
        0x68,                         /* 35: PLA */
        0x28,                         /* 36: PLP */
        0x6C, 0x30, 0xB0              /* 37: JMP ($B030) */
    };

    /* Mask Timer 1 first while installing stub */
    *via_ier = 0x40U;
    *via_ifr = 0x40U;

    g_saved_irqv4  = *irqv4;
    g_saved_acr_t1 = (uint8_t)(*via_acr & 0x40U);
    *saved_v4      = g_saved_irqv4;
    *pflag         = 0;

    for (uint8_t i = 0; i < sizeof(t1_isr_stub); i++) {
        stub[i] = t1_isr_stub[i];
    }

    *irqv4    = 0xB002U;
    *via_acr  = (uint8_t)((*via_acr & 0xBFU) | 0x40U); /* T1 continuous free-run */
    *via_t1cl = 0xFFU;
    *via_t1ch = 0xFFU; /* ~65,536 cycles (~8.2 ms @ 8 MHz) */
    /* Timer 1 stays masked until OP_GO spawns a 2nd goroutine */
    g_preempt_armed = 1;
}

static void goz_preempt_fini(void) {
    if (!g_preempt_armed) return;
    volatile uint8_t  *via_acr = (volatile uint8_t  *)0x00A80BUL;
    volatile uint8_t  *via_ifr = (volatile uint8_t  *)0x00A80DUL;
    volatile uint8_t  *via_ier = (volatile uint8_t  *)0x00A80EUL;
    volatile uint16_t *irqv4   = (volatile uint16_t *)0x00A400UL;
    volatile uint16_t *pflag   = (volatile uint16_t *)0x00B000UL;

    *via_ier = 0x40U;  /* Disable Timer 1 IRQ (leaves SD CA1 untouched) */
    *via_ifr = 0x40U;  /* Clear any pending Timer 1 flag */
    *via_acr = (uint8_t)((*via_acr & 0xBFU) | g_saved_acr_t1);
    *irqv4   = g_saved_irqv4;
    *pflag   = 0;
    g_preempt_armed = 0;
}
#endif

int goz_vm_run(goz_vm_t *vm) {
    g_active_vm = vm;
    goz_maps_reset();
    memset(vm->frame_base, 0, GOZ_FRAME_SIZE);
    wr_u16(vm->frame_base + 6, vm->entry_func_id);
    vm->cur_g = 0;
    vm->gs[0].state = G_RUNNABLE;
    vm->gs[0].frame_off = 0;

#if defined(__CALYPSI_TARGET_65816__) || defined(AIM65_NEO)
    if (!vm->trace) {
        uint32_t code_addr = (uint32_t)(uintptr_t)vm->code;
        g_goz_code_base = (uint16_t)(code_addr & 0xFFFFU);
        g_goz_code_bank = (uint8_t)((code_addr >> 16) & 0xFFU);
        for (uint16_t i = 0; i < vm->func_count; i++) {
            g_goz_func_offsets[i] = (uint16_t)(g_goz_code_base + vm->funcs[i].code_offset);
        }
        for (uint16_t i = 0; i < vm->const_count; i++) {
            if (vm->consts[i].len >= 4) {
                g_goz_const_vals[i] = rd_u32(vm->consts[i].payload);
            }
        }
        g_goz_entry_ip = g_goz_func_offsets[vm->entry_func_id];
        goz_preempt_init();
        int rc = goz_asm_run();
        goz_preempt_fini();
        return rc;
    }
#endif

    uint16_t sp = 0;
    uint16_t ip = vm->funcs[vm->entry_func_id].code_offset;
    const uint8_t *code = vm->code;

    for (;;) {
        uint8_t *f = vm->frame_base + ((size_t)sp * GOZ_FRAME_SIZE);
        uint8_t op = code[ip];

        if (vm->trace) {
            fprintf(stderr, "[TRACE sp=%u ip=$%04X op=$%02X]\n", sp, ip, op);
        }

        switch (op) {
        case OP_HALT:
            return 0;
        case OP_LOAD_I16: {
            int16_t imm = (int16_t)rd_u16(code + ip + 2);
            set_i32(f, code[ip + 1], (int32_t)imm);
            ip += 4;
            break;
        }
        case OP_LOAD_CONST: {
            uint16_t cid = rd_u16(code + ip + 2);
            memcpy(f + code[ip + 1], vm->consts[cid].payload, 4);
            ip += 4;
            break;
        }
        case OP_MOV32:
            memcpy(f + code[ip + 1], f + code[ip + 2], 4);
            ip += 3;
            break;
        case OP_JMP:
            ip = rd_u16(code + ip + 1);
            break;
        case OP_JZ:
            ip = (get_i32(f, code[ip + 1]) == 0) ? rd_u16(code + ip + 2) : (uint16_t)(ip + 4);
            break;
        case OP_JNZ:
            ip = (get_i32(f, code[ip + 1]) != 0) ? rd_u16(code + ip + 2) : (uint16_t)(ip + 4);
            break;
        case OP_ADD_I32:
            set_i32(f, code[ip + 1], get_i32(f, code[ip + 2]) + get_i32(f, code[ip + 3]));
            ip += 4;
            break;
        case OP_SUB_I32:
            set_i32(f, code[ip + 1], get_i32(f, code[ip + 2]) - get_i32(f, code[ip + 3]));
            ip += 4;
            break;
        case OP_MUL_I32:
            set_i32(f, code[ip + 1], vm_i32_mul(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_DIV_I32:
            set_i32(f, code[ip + 1], vm_i32_div(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_MOD_I32:
            set_i32(f, code[ip + 1], vm_i32_mod(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_NEG_I32:
            set_i32(f, code[ip + 1], vm_i32_neg(get_i32(f, code[ip + 2])));
            ip += 3;
            break;
        case OP_CMP_LT_I32:
            set_i32(f, code[ip + 1], vm_i32_cmp(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])) < 0);
            ip += 4;
            break;
        case OP_CMP_LE_I32:
            set_i32(f, code[ip + 1], vm_i32_cmp(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])) <= 0);
            ip += 4;
            break;
        case OP_CMP_EQ_I32:
            set_i32(f, code[ip + 1], vm_i32_cmp(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])) == 0);
            ip += 4;
            break;
        case OP_CMP_NE_I32:
            set_i32(f, code[ip + 1], vm_i32_cmp(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])) != 0);
            ip += 4;
            break;
        case OP_CMP_GT_I32:
            set_i32(f, code[ip + 1], vm_i32_cmp(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])) > 0);
            ip += 4;
            break;
        case OP_CMP_GE_I32:
            set_i32(f, code[ip + 1], vm_i32_cmp(get_i32(f, code[ip + 2]), get_i32(f, code[ip + 3])) >= 0);
            ip += 4;
            break;
        case OP_ADD_F32:
            set_f32(f, code[ip + 1], vm_f32_add(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_SUB_F32:
            set_f32(f, code[ip + 1], vm_f32_sub(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_MUL_F32:
            set_f32(f, code[ip + 1], vm_f32_mul(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_DIV_F32:
            set_f32(f, code[ip + 1], vm_f32_div(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])));
            ip += 4;
            break;
        case OP_NEG_F32:
            set_f32(f, code[ip + 1], vm_f32_sub(0.0f, get_f32(f, code[ip + 2])));
            ip += 3;
            break;
        case OP_CMP_LT_F32:
            set_i32(f, code[ip + 1], vm_f32_cmp(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])) < 0);
            ip += 4;
            break;
        case OP_CMP_LE_F32:
            set_i32(f, code[ip + 1], vm_f32_cmp(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])) <= 0);
            ip += 4;
            break;
        case OP_CMP_EQ_F32:
            set_i32(f, code[ip + 1], vm_f32_cmp(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])) == 0);
            ip += 4;
            break;
        case OP_CMP_NE_F32:
            set_i32(f, code[ip + 1], vm_f32_cmp(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])) != 0);
            ip += 4;
            break;
        case OP_CMP_GT_F32:
            set_i32(f, code[ip + 1], vm_f32_cmp(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])) > 0);
            ip += 4;
            break;
        case OP_CMP_GE_F32:
            set_i32(f, code[ip + 1], vm_f32_cmp(get_f32(f, code[ip + 2]), get_f32(f, code[ip + 3])) >= 0);
            ip += 4;
            break;
        case OP_I32_TO_F32:
            set_f32(f, code[ip + 1], vm_i32_to_f32(get_i32(f, code[ip + 2])));
            ip += 3;
            break;
        case OP_F32_TO_I32:
            set_i32(f, code[ip + 1], vm_f32_to_i32(get_f32(f, code[ip + 2])));
            ip += 3;
            break;
        case OP_CALL: {
            if (sp + 1 >= GOZ_MAX_FRAMES) return -3;
            uint8_t  dst  = code[ip + 1];
            uint16_t fid  = rd_u16(code + ip + 2);
            uint8_t  argc = code[ip + 4];
            uint8_t *nf   = vm->frame_base + ((size_t)(sp + 1) * GOZ_FRAME_SIZE);
            memset(nf, 0, GOZ_FRAME_SIZE);
            wr_u16(nf + 0, (uint16_t)(ip + 5 + argc));
            nf[3] = dst;
            wr_u16(nf + 6, fid);
            for (uint8_t i = 0; i < argc; i++) {
                memcpy(nf + 0x10 + (i * 4), f + code[ip + 5 + i], 4);
            }
            sp++;
            ip = vm->funcs[fid].code_offset;
            break;
        }
        case OP_RET: {
            uint8_t ret_slot = code[ip + 1];
            if (sp == 0) return 0;
            uint32_t ret_val = ret_slot ? rd_u32(f + ret_slot) : 0;
            uint16_t ret_ip  = rd_u16(f + 0);
            uint8_t  dst     = f[3];
            sp--;
            if (dst) {
                wr_u32(vm->frame_base + ((size_t)sp * GOZ_FRAME_SIZE) + dst, ret_val);
            }
            ip = ret_ip;
            break;
        }
        case OP_PRINT_SPACE:
        case OP_PRINT_NL:
            exec_slow_op(vm, f, sp, op, 0, 0, 0);
            ip += 1;
            break;
        case OP_PRINT_I32:
        case OP_PRINT_F32:
        case OP_PRINT_BOOL:
        case OP_PRINT_STR:
            exec_slow_op(vm, f, sp, op, code[ip + 1], 0, 0);
            ip += 2;
            break;
        case OP_LOAD32:
        case OP_STORE32:
        case OP_LOAD8:
        case OP_STORE8:
        case OP_LEN:
        case OP_STR_TO_BYTES:
        case OP_BYTES_TO_STR:
            exec_slow_op(vm, f, sp, op, code[ip + 1], code[ip + 2], 0);
            ip += 3;
            break;
        case OP_ALLOC:
        case OP_FIELD_ADDR:
        case OP_INDEX_ADDR1:
        case OP_INDEX_ADDR4:
        case OP_SLICE_FROM_ARR:
        case OP_LOAD_STR:
            exec_slow_op(vm, f, sp, op, code[ip + 1], code[ip + 2], code[ip + 3]);
            ip += 4;
            break;
        default:
            fprintf(stderr, "goz_vm: unknown opcode 0x%02X at $%04X\n", op, ip);
            return -4;
        }
    }
}
