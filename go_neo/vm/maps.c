#include "maps.h"
#include "goz_vm.h"
#include <stdlib.h>
#include <string.h>

static goz_map_t g_maps[GOZ_MAX_MAPS];
static uint8_t   g_map_count = 0;

static inline uint32_t map_rd_u32(const uint8_t *p) {
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static inline const uint8_t *map_heap_ptr(goz_vm_t *vm, uint32_t h) {
    return vm->heap_mem + (h - GOZ_HEAP_BASE_OFF);
}

static uint32_t hash_key(goz_vm_t *vm, uint8_t kind, uint32_t key) {
    if (kind == MAP_KEY_STR) {
        const uint8_t *hdr = map_heap_ptr(vm, key);
        uint32_t data_h = map_rd_u32(hdr + 0);
        uint16_t slen   = (uint16_t)map_rd_u32(hdr + 4);
        const uint8_t *s = map_heap_ptr(vm, data_h);
        uint32_t h = 2166136261UL;
        for (uint16_t i = 0; i < slen; i++) {
            h ^= (uint32_t)s[i];
            h *= 16777619UL;
        }
        return h;
    }
    return key * 2654435761UL;
}

static int keys_equal(goz_vm_t *vm, uint8_t kind, uint32_t a, uint32_t b) {
    if (kind == MAP_KEY_STR) {
        const uint8_t *ha = map_heap_ptr(vm, a);
        const uint8_t *hb = map_heap_ptr(vm, b);
        uint16_t la = (uint16_t)map_rd_u32(ha + 4);
        uint16_t lb = (uint16_t)map_rd_u32(hb + 4);
        if (la != lb) return 0;
        if (la == 0) return 1;
        const uint8_t *sa = map_heap_ptr(vm, map_rd_u32(ha + 0));
        const uint8_t *sb = map_heap_ptr(vm, map_rd_u32(hb + 0));
        return memcmp(sa, sb, la) == 0;
    }
    return a == b;
}

static void map_alloc_tables(goz_map_t *m, uint16_t cap) {
    m->cap        = cap;
    m->count      = 0;
    m->used_slots = 0;
    m->state      = (uint8_t *)calloc(cap, sizeof(uint8_t));
    m->keys       = (uint32_t *)calloc(cap, sizeof(uint32_t));
    m->vals       = (uint32_t *)calloc(cap, sizeof(uint32_t));
}

static void map_grow(goz_vm_t *vm, goz_map_t *m) {
    uint16_t  old_cap   = m->cap;
    uint8_t  *old_state = m->state;
    uint32_t *old_keys  = m->keys;
    uint32_t *old_vals  = m->vals;

    uint16_t new_cap = (uint16_t)(old_cap * 2U);
    map_alloc_tables(m, new_cap);

    uint16_t mask = (uint16_t)(new_cap - 1U);
    for (uint16_t i = 0; i < old_cap; i++) {
        if (old_state[i] != MAP_SLOT_USED) continue;
        uint16_t idx = (uint16_t)(hash_key(vm, m->key_kind, old_keys[i]) & mask);
        while (m->state[idx] == MAP_SLOT_USED) {
            idx = (uint16_t)((idx + 1U) & mask);
        }
        m->state[idx] = MAP_SLOT_USED;
        m->keys[idx]  = old_keys[i];
        m->vals[idx]  = old_vals[i];
        m->count++;
        m->used_slots++;
    }

    free(old_state);
    free(old_keys);
    free(old_vals);
}

void goz_maps_reset(void) {
    for (uint8_t i = 0; i < g_map_count; i++) {
        free(g_maps[i].state);
        free(g_maps[i].keys);
        free(g_maps[i].vals);
        memset(&g_maps[i], 0, sizeof(goz_map_t));
    }
    g_map_count = 0;
}

uint32_t goz_map_make(uint8_t key_kind) {
    if (g_map_count >= GOZ_MAX_MAPS) return 0;
    uint8_t id = g_map_count++;
    goz_map_t *m = &g_maps[id];
    memset(m, 0, sizeof(*m));
    m->key_kind = key_kind;
    map_alloc_tables(m, 8);
    return GOZ_MAP_HANDLE_BIT | (uint32_t)id;
}

void goz_map_set(goz_vm_t *vm, uint32_t handle, uint32_t key, uint32_t val) {
    uint8_t id = (uint8_t)(handle & 0xFFU);
    goz_map_t *m = &g_maps[id];
    if ((uint32_t)(m->used_slots + 1U) * 10U >= (uint32_t)m->cap * 7U) {
        map_grow(vm, m);
    }
    uint16_t mask = (uint16_t)(m->cap - 1U);
    uint16_t idx  = (uint16_t)(hash_key(vm, m->key_kind, key) & mask);
    int16_t  first_tomb = -1;

    for (uint16_t step = 0; step < m->cap; step++) {
        uint8_t st = m->state[idx];
        if (st == MAP_SLOT_EMPTY) {
            uint16_t dst = (first_tomb >= 0) ? (uint16_t)first_tomb : idx;
            if (m->state[dst] == MAP_SLOT_EMPTY) m->used_slots++;
            m->state[dst] = MAP_SLOT_USED;
            m->keys[dst]  = key;
            m->vals[dst]  = val;
            m->count++;
            return;
        }
        if (st == MAP_SLOT_TOMB) {
            if (first_tomb < 0) first_tomb = (int16_t)idx;
        } else if (keys_equal(vm, m->key_kind, m->keys[idx], key)) {
            m->vals[idx] = val;
            return;
        }
        idx = (uint16_t)((idx + 1U) & mask);
    }
}

uint32_t goz_map_get(goz_vm_t *vm, uint32_t handle, uint32_t key, uint8_t *found_out) {
    uint8_t id = (uint8_t)(handle & 0xFFU);
    goz_map_t *m = &g_maps[id];
    uint16_t mask = (uint16_t)(m->cap - 1U);
    uint16_t idx  = (uint16_t)(hash_key(vm, m->key_kind, key) & mask);

    for (uint16_t step = 0; step < m->cap; step++) {
        uint8_t st = m->state[idx];
        if (st == MAP_SLOT_EMPTY) break;
        if (st == MAP_SLOT_USED && keys_equal(vm, m->key_kind, m->keys[idx], key)) {
            if (found_out) *found_out = 1;
            return m->vals[idx];
        }
        idx = (uint16_t)((idx + 1U) & mask);
    }
    if (found_out) *found_out = 0;
    return 0;
}

void goz_map_delete(goz_vm_t *vm, uint32_t handle, uint32_t key) {
    uint8_t id = (uint8_t)(handle & 0xFFU);
    goz_map_t *m = &g_maps[id];
    uint16_t mask = (uint16_t)(m->cap - 1U);
    uint16_t idx  = (uint16_t)(hash_key(vm, m->key_kind, key) & mask);

    for (uint16_t step = 0; step < m->cap; step++) {
        uint8_t st = m->state[idx];
        if (st == MAP_SLOT_EMPTY) return;
        if (st == MAP_SLOT_USED && keys_equal(vm, m->key_kind, m->keys[idx], key)) {
            m->state[idx] = MAP_SLOT_TOMB;
            m->count--;
            return;
        }
        idx = (uint16_t)((idx + 1U) & mask);
    }
}

uint32_t goz_map_len(uint32_t handle) {
    uint8_t id = (uint8_t)(handle & 0xFFU);
    return (uint32_t)g_maps[id].count;
}
