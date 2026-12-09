#pragma once
#include <atomic>
#include <stddef.h>
#include <stdint.h>

namespace term {

static constexpr uint8_t I2C_SLAVE_ADDR = 0x42;
static constexpr uint8_t PIN_I2C_SDA    = 2;    // Feather RP2040 SDA (Wire1)
static constexpr uint8_t PIN_I2C_SCL    = 3;    // Feather RP2040 SCL (Wire1)

// Lock-free Single-Producer / Single-Consumer ring buffer.
// Producer: Core 0 Wire1 onReceive() ISR.
// Consumer: Core 1 VT100 / SPI TFT renderer.
template <size_t Capacity = 4096>
class RingBuffer {
  static_assert((Capacity & (Capacity - 1)) == 0, "Capacity must be a power of 2");
  static_assert(Capacity >= 16, "Capacity must be >= 16");

 public:
  static constexpr size_t kMask = Capacity - 1;

  bool push(uint8_t byte) {
    const uint32_t head = head_.load(std::memory_order_relaxed);
    const uint32_t tail = tail_.load(std::memory_order_acquire);
    if ((head - tail) >= Capacity) {
      dropped_.fetch_add(1, std::memory_order_relaxed);
      return false;
    }
    buf_[head & kMask] = byte;
    head_.store(head + 1, std::memory_order_release);
    return true;
  }

  bool pop(uint8_t &out) {
    const uint32_t tail = tail_.load(std::memory_order_relaxed);
    const uint32_t head = head_.load(std::memory_order_acquire);
    if (head == tail) {
      return false;
    }
    out = buf_[tail & kMask];
    tail_.store(tail + 1, std::memory_order_release);
    return true;
  }

  size_t available() const {
    const uint32_t head = head_.load(std::memory_order_acquire);
    const uint32_t tail = tail_.load(std::memory_order_acquire);
    return static_cast<size_t>(head - tail);
  }

  size_t free_space() const {
    const size_t used = available();
    return (used >= Capacity) ? 0 : (Capacity - used);
  }

  // Optional I2C status read (0x85): free space in 16-byte units (0x00=full, 0xFF=ready)
  uint8_t free_units_16() const {
    const size_t units = free_space() >> 4;
    return (units >= 0xFFu) ? 0xFFu : static_cast<uint8_t>(units);
  }

  uint32_t dropped() const {
    return dropped_.load(std::memory_order_relaxed);
  }

  void clear() {
    head_.store(0, std::memory_order_relaxed);
    tail_.store(0, std::memory_order_relaxed);
    dropped_.store(0, std::memory_order_relaxed);
  }

 private:
  uint8_t buf_[Capacity] = {};
  std::atomic<uint32_t> head_{0};
  std::atomic<uint32_t> tail_{0};
  std::atomic<uint32_t> dropped_{0};
};

} // namespace term
