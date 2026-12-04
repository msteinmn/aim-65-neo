#ifndef GOZ_MAPS_H
#define GOZ_MAPS_H

#include <stdint.h>

#define GOZ_MAP_HANDLE_BIT  0x40000000UL
#define GOZ_MAX_MAPS        32

enum {
    MAP_KEY_INT = 0,
    MAP_KEY_STR = 1
};

enum {
    MAP_SLOT_EMPTY = 0,
    MAP_SLOT_USED  = 1,
    MAP_SLOT_TOMB  = 2
};

typedef struct {
    uint8_t   key_kind;
    uint16_t  cap;
    uint16_t  count;
    uint16_t  used_slots;
    uint8_t  *state;
    uint32_t *keys;
    uint32_t *vals;
} goz_map_t;

struct goz_vm_s;

void     goz_maps_reset(void);
uint32_t goz_map_make(uint8_t key_kind);
void     goz_map_set(struct goz_vm_s *vm, uint32_t handle, uint32_t key, uint32_t val);
uint32_t goz_map_get(struct goz_vm_s *vm, uint32_t handle, uint32_t key, uint8_t *found_out);
void     goz_map_delete(struct goz_vm_s *vm, uint32_t handle, uint32_t key);
uint32_t goz_map_len(uint32_t handle);

#endif /* GOZ_MAPS_H */
