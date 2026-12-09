// AIM-65 NEO On-Board CPLD JTAG Programmer (DirtyJTAG v2)
// Target Board: Adafruit Feather RP2040 with USB Type A Host
// Arduino IDE Settings:
//   Board:     Adafruit Feather RP2040 USB Host (earlephilhower/arduino-pico)
//   USB Stack: Adafruit TinyUSB

#include <Arduino.h>
#include <Adafruit_TinyUSB.h>
#include "djtag_core.h"

Adafruit_USBD_WebUSB usb_jtag;

struct ArduinoJtagIO {
  void pin_input(uint8_t pin) { pinMode(pin, INPUT); }
  void pin_output(uint8_t pin) { pinMode(pin, OUTPUT); }
  void write_pin(uint8_t pin, bool high) { digitalWrite(pin, high ? HIGH : LOW); }
  bool read_pin(uint8_t pin) { return digitalRead(pin) != LOW; }
  void delay_us(uint32_t us) { delayMicroseconds(us); }
  uint32_t now_ms() { return millis(); }
  void usb_write(const uint8_t *data, size_t len) {
    usb_jtag.write(data, len);
    usb_jtag.flush();
  }
};

static ArduinoJtagIO g_io;
static djtag::Engine<ArduinoJtagIO> g_engine(g_io);

void setup() {
  g_engine.init();

  TinyUSBDevice.setID(djtag::VID, djtag::PID);
  TinyUSBDevice.setManufacturerDescriptor("AIM-65 NEO");
  TinyUSBDevice.setProductDescriptor("DirtyJTAG");

  usb_jtag.begin();
}

void loop() {
  bool mounted = TinyUSBDevice.mounted();
  if (!mounted) {
    g_engine.poll_idle(false);
    return;
  }

  if (usb_jtag.available()) {
    uint8_t rx_buf[64];
    size_t n = usb_jtag.read(rx_buf, sizeof(rx_buf));
    if (n > 0) {
      g_engine.handle_packet(rx_buf, n);
    }
  } else {
    g_engine.poll_idle(true);
  }
}
