#include "../djtag_core.h"

#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>

// Virtual IEEE 1149.1 JTAG TAP (simulates Altera/Intel MAX II IDCODE 0x020A10DD)
class VirtualJtagTap {
 public:
  enum State {
    TLR, RTI,
    SEL_DR, CAP_DR, SHIFT_DR, EXIT1_DR, PAUSE_DR, EXIT2_DR, UPDATE_DR,
    SEL_IR, CAP_IR, SHIFT_IR, EXIT1_IR, PAUSE_IR, EXIT2_IR, UPDATE_IR
  };

  static constexpr uint32_t CPLD_IDCODE = 0x020A10DDu;

  void clock_edge(bool tms, bool tdi) {
    // Rising TCK: sample TMS/TDI and advance TAP state
    switch (state_) {
      case TLR:       state_ = tms ? TLR      : RTI;      break;
      case RTI:       state_ = tms ? SEL_DR   : RTI;      break;
      case SEL_DR:    state_ = tms ? SEL_IR   : CAP_DR;   break;
      case CAP_DR:
        dr_shift_ = CPLD_IDCODE;
        state_ = tms ? EXIT1_DR : SHIFT_DR;
        break;
      case SHIFT_DR:
        dr_shift_ = (dr_shift_ >> 1) | (tdi ? 0x80000000u : 0u);
        state_ = tms ? EXIT1_DR : SHIFT_DR;
        break;
      case EXIT1_DR:  state_ = tms ? UPDATE_DR : PAUSE_DR; break;
      case PAUSE_DR:  state_ = tms ? EXIT2_DR  : PAUSE_DR; break;
      case EXIT2_DR:  state_ = tms ? UPDATE_DR : SHIFT_DR; break;
      case UPDATE_DR: state_ = tms ? SEL_DR    : RTI;      break;
      case SEL_IR:    state_ = tms ? TLR       : CAP_IR;   break;
      case CAP_IR:    state_ = tms ? EXIT1_IR  : SHIFT_IR; break;
      case SHIFT_IR:  state_ = tms ? EXIT1_IR  : SHIFT_IR; break;
      case EXIT1_IR:  state_ = tms ? UPDATE_IR : PAUSE_IR; break;
      case PAUSE_IR:  state_ = tms ? EXIT2_IR  : PAUSE_IR; break;
      case EXIT2_IR:  state_ = tms ? UPDATE_IR : SHIFT_IR; break;
      case UPDATE_IR: state_ = tms ? SEL_DR    : RTI;      break;
    }
  }

  void falling_edge() {
    if (state_ == SHIFT_DR) {
      tdo_ = (dr_shift_ & 1u) != 0;
    }
  }

  bool tdo() const { return tdo_; }
  State state() const { return state_; }

 private:
  State    state_    = TLR;
  uint32_t dr_shift_ = CPLD_IDCODE;
  bool     tdo_      = false;
};

struct MockJtagIO {
  bool is_output[32] = {};
  bool pin_val[32]   = {};
  bool prev_tck      = false;
  uint32_t ms        = 0;
  std::vector<uint8_t> usb_tx;
  VirtualJtagTap tap;

  void pin_input(uint8_t pin)  { is_output[pin] = false; }
  void pin_output(uint8_t pin) { is_output[pin] = true; }

  void write_pin(uint8_t pin, bool high) {
    pin_val[pin] = high;
    if (pin == djtag::PIN_TCK) {
      if (!prev_tck && high) {
        tap.clock_edge(pin_val[djtag::PIN_TMS], pin_val[djtag::PIN_TDI]);
      } else if (prev_tck && !high) {
        tap.falling_edge();
      }
      prev_tck = high;
    }
  }

  bool read_pin(uint8_t pin) {
    assert(pin == djtag::PIN_TDO);
    assert(!is_output[djtag::PIN_TDO]); // TDO must never be driven
    return tap.tdo();
  }

  void delay_us(uint32_t) {}
  uint32_t now_ms() { return ms; }

  void usb_write(const uint8_t *data, size_t len) {
    usb_tx.insert(usb_tx.end(), data, data + len);
  }

  bool all_hiz() const {
    return !is_output[djtag::PIN_TMS] && !is_output[djtag::PIN_TDI] &&
           !is_output[djtag::PIN_TCK] && !is_output[djtag::PIN_TDO];
  }
};

static uint8_t bitrev8(uint8_t b) {
  uint8_t r = 0;
  for (int i = 0; i < 8; ++i) {
    r = static_cast<uint8_t>((r << 1) | ((b >> i) & 1u));
  }
  return r;
}

int main() {
  MockJtagIO io;
  djtag::Engine<MockJtagIO> eng(io);

  // 1. Boot state must be strictly Hi-Z
  eng.init();
  assert(io.all_hiz());
  assert(!eng.bus_active());

  // 2. CMD_INFO must reply "DJTAG2\n" without driving JTAG pins
  {
    uint8_t pkt[] = { djtag::CMD_INFO, djtag::CMD_STOP };
    eng.handle_packet(pkt, sizeof(pkt));
    assert(io.all_hiz());
    assert(io.usb_tx.size() == 7);
    assert(std::memcmp(io.usb_tx.data(), "DJTAG2\n", 7) == 0);
    io.usb_tx.clear();
  }

  // 3. CMD_FREQ updates timing
  {
    uint8_t pkt[] = { djtag::CMD_FREQ, 0x00, 0xFA }; // 250 kHz -> 2 us half-period
    eng.handle_packet(pkt, sizeof(pkt));
    assert(eng.half_period_us() == 2);
  }

  // 4. Reset TAP (5x TMS=1), enter SHIFT_DR (TMS: 0, 1, 0, 0), shift out 32-bit IDCODE
  {
    uint8_t nav[] = {
      djtag::CMD_CLK, djtag::SIG_TMS, 5,   // -> Test-Logic-Reset
      djtag::CMD_CLK, 0,              1,   // -> Run-Test/Idle
      djtag::CMD_CLK, djtag::SIG_TMS, 1,   // -> Select-DR-Scan
      djtag::CMD_CLK, 0,              2,   // -> Capture-DR -> Shift-DR
      djtag::CMD_XFER, 32, 0x00, 0x00, 0x00, 0x00
    };
    eng.handle_packet(nav, sizeof(nav));
    assert(eng.bus_active());
    assert(io.is_output[djtag::PIN_TMS] && io.is_output[djtag::PIN_TDI] && io.is_output[djtag::PIN_TCK]);
    assert(!io.is_output[djtag::PIN_TDO]);
    assert(io.usb_tx.size() == 4);

    // DirtyJTAG shifts MSB-first per byte; JTAG IDCODE shifts LSB-first
    uint32_t idcode =
        (uint32_t(bitrev8(io.usb_tx[0])) << 0)  |
        (uint32_t(bitrev8(io.usb_tx[1])) << 8)  |
        (uint32_t(bitrev8(io.usb_tx[2])) << 16) |
        (uint32_t(bitrev8(io.usb_tx[3])) << 24);
    assert(idcode == VirtualJtagTap::CPLD_IDCODE);
    io.usb_tx.clear();
  }

  // 5. Partial byte XFER (5 bits) + FLAG_NO_READ
  {
    uint8_t pkt[] = {
      static_cast<uint8_t>(djtag::CMD_XFER | djtag::FLAG_NO_READ), 5, 0xA8
    };
    eng.handle_packet(pkt, sizeof(pkt));
    assert(io.usb_tx.empty());
  }

  // 6. Idle timeout (500 ms) must release JTAG pins back to Hi-Z
  io.ms += 499;
  eng.poll_idle(true);
  assert(eng.bus_active());
  io.ms += 1;
  eng.poll_idle(true);
  assert(!eng.bus_active());
  assert(io.all_hiz());

  // 7. USB unmount must immediately release JTAG pins to Hi-Z
  {
    uint8_t pkt[] = { djtag::CMD_SETSIG, djtag::SIG_TMS, djtag::SIG_TMS };
    eng.handle_packet(pkt, sizeof(pkt));
    assert(eng.bus_active());
    eng.poll_idle(false);
    assert(!eng.bus_active());
    assert(io.all_hiz());
  }

  std::printf("[PASS] RP2040 DirtyJTAG v2 host simulation (IDCODE=0x%08X, Hi-Z idle & unmount verified)\n",
              VirtualJtagTap::CPLD_IDCODE);
  return 0;
}
