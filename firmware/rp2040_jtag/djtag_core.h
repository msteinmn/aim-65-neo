#pragma once
#include <stddef.h>
#include <stdint.h>

namespace djtag {

static constexpr uint8_t PIN_TMS = 4;   // D4 -> R155 (100R) -> CPLD Pin 22
static constexpr uint8_t PIN_TDI = 5;   // D5 -> R156 (100R) -> CPLD Pin 23
static constexpr uint8_t PIN_TCK = 6;   // D6 -> R157 (100R) -> CPLD Pin 24
static constexpr uint8_t PIN_TDO = 9;   // D9 -> R158 (100R) -> CPLD Pin 25

static constexpr uint16_t VID = 0x1209;
static constexpr uint16_t PID = 0xC0CA;

static constexpr uint8_t CMD_STOP   = 0x00;
static constexpr uint8_t CMD_INFO   = 0x01;
static constexpr uint8_t CMD_FREQ   = 0x02;
static constexpr uint8_t CMD_XFER   = 0x03;
static constexpr uint8_t CMD_SETSIG = 0x04;
static constexpr uint8_t CMD_GETSIG = 0x05;
static constexpr uint8_t CMD_CLK    = 0x06;

static constexpr uint8_t FLAG_EXTEND_LENGTH = 0x40;
static constexpr uint8_t FLAG_NO_READ       = 0x80; // CMD_XFER
static constexpr uint8_t FLAG_CLK_READOUT   = 0x80; // CMD_CLK

static constexpr uint8_t SIG_TCK = (1u << 1);
static constexpr uint8_t SIG_TDI = (1u << 2);
static constexpr uint8_t SIG_TDO = (1u << 3);
static constexpr uint8_t SIG_TMS = (1u << 4);

static constexpr uint32_t IDLE_HIZ_TIMEOUT_MS = 500;

template <typename IO>
class Engine {
 public:
  explicit Engine(IO &io) : io_(io) {}

  void init() { release_hiz(); }

  bool bus_active() const { return bus_active_; }
  uint32_t half_period_us() const { return half_period_us_; }

  void release_hiz() {
    io_.pin_input(PIN_TMS);
    io_.pin_input(PIN_TDI);
    io_.pin_input(PIN_TCK);
    io_.pin_input(PIN_TDO);
    bus_active_ = false;
  }

  void acquire_bus() {
    if (!bus_active_) {
      io_.pin_input(PIN_TDO);
      io_.write_pin(PIN_TCK, false);
      io_.write_pin(PIN_TMS, true);
      io_.write_pin(PIN_TDI, false);
      io_.pin_output(PIN_TCK);
      io_.pin_output(PIN_TMS);
      io_.pin_output(PIN_TDI);
      bus_active_ = true;
    }
    last_activity_ms_ = io_.now_ms();
  }

  void poll_idle(bool usb_mounted) {
    if (!usb_mounted) {
      if (bus_active_) release_hiz();
      return;
    }
    if (bus_active_ && (io_.now_ms() - last_activity_ms_ >= IDLE_HIZ_TIMEOUT_MS)) {
      release_hiz();
    }
  }

  void set_freq_khz(uint16_t khz) {
    if (khz == 0 || khz >= 1000) {
      half_period_us_ = 0;
    } else {
      half_period_us_ = 500u / khz;
    }
  }

  void handle_packet(const uint8_t *buf, size_t len) {
    size_t i = 0;
    uint8_t tx_buf[64];

    while (i < len) {
      uint8_t raw_cmd = buf[i++];
      uint8_t cmd     = raw_cmd & 0x0F;

      switch (cmd) {
        case CMD_STOP:
          return;

        case CMD_INFO: {
          static const uint8_t info[] = "DJTAG2\n";
          io_.usb_write(info, sizeof(info) - 1);
          break;
        }

        case CMD_FREQ: {
          if (i + 2 > len) return;
          uint16_t khz = static_cast<uint16_t>((uint16_t(buf[i]) << 8) | buf[i + 1]);
          i += 2;
          set_freq_khz(khz);
          break;
        }

        case CMD_SETSIG: {
          if (i + 2 > len) return;
          uint8_t mask  = buf[i++];
          uint8_t state = buf[i++];
          acquire_bus();
          if (mask & SIG_TCK) io_.write_pin(PIN_TCK, (state & SIG_TCK) != 0);
          if (mask & SIG_TDI) io_.write_pin(PIN_TDI, (state & SIG_TDI) != 0);
          if (mask & SIG_TMS) io_.write_pin(PIN_TMS, (state & SIG_TMS) != 0);
          break;
        }

        case CMD_GETSIG: {
          acquire_bus();
          uint8_t sig = io_.read_pin(PIN_TDO) ? SIG_TDO : 0;
          io_.usb_write(&sig, 1);
          break;
        }

        case CMD_CLK: {
          if (i + 2 > len) return;
          uint8_t sigs   = buf[i++];
          uint8_t cycles = buf[i++];
          acquire_bus();
          io_.write_pin(PIN_TMS, (sigs & SIG_TMS) != 0);
          io_.write_pin(PIN_TDI, (sigs & SIG_TDI) != 0);
          for (uint8_t c = 0; c < cycles; ++c) {
            io_.write_pin(PIN_TCK, false);
            delay_half_cycle();
            io_.write_pin(PIN_TCK, true);
            delay_half_cycle();
          }
          io_.write_pin(PIN_TCK, false);
          if (raw_cmd & FLAG_CLK_READOUT) {
            uint8_t tdo = io_.read_pin(PIN_TDO) ? SIG_TDO : 0;
            io_.usb_write(&tdo, 1);
          }
          break;
        }

        case CMD_XFER: {
          if (i >= len) return;
          uint16_t nbits = buf[i++];
          if (raw_cmd & FLAG_EXTEND_LENGTH) {
            nbits += 256;
          }
          uint16_t nbytes = static_cast<uint16_t>((nbits + 7) / 8);
          if (i + nbytes > len || nbytes > sizeof(tx_buf)) return;

          acquire_bus();
          uint16_t bits_left = nbits;
          for (uint16_t b = 0; b < nbytes; ++b) {
            uint8_t out_byte = buf[i++];
            uint8_t in_byte  = 0;
            uint8_t chunk    = (bits_left >= 8) ? 8 : static_cast<uint8_t>(bits_left);
            for (uint8_t bit = 0; bit < chunk; ++bit) {
              io_.write_pin(PIN_TDI, (out_byte & 0x80) != 0);
              out_byte <<= 1;
              io_.write_pin(PIN_TCK, false);
              delay_half_cycle();
              in_byte = static_cast<uint8_t>((in_byte << 1) | (io_.read_pin(PIN_TDO) ? 1u : 0u));
              io_.write_pin(PIN_TCK, true);
              delay_half_cycle();
            }
            if (chunk < 8) {
              in_byte <<= (8 - chunk);
            }
            tx_buf[b] = in_byte;
            bits_left -= chunk;
          }
          io_.write_pin(PIN_TCK, false);

          if (!(raw_cmd & FLAG_NO_READ)) {
            io_.usb_write(tx_buf, nbytes);
          }
          break;
        }

        default:
          return;
      }
    }
  }

 private:
  void delay_half_cycle() {
    if (half_period_us_ > 0) {
      io_.delay_us(half_period_us_);
    }
  }

  IO      &io_;
  bool     bus_active_      = false;
  uint32_t last_activity_ms_ = 0;
  uint32_t half_period_us_  = 1;
};

} // namespace djtag
