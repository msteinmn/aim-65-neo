// AIM-65 NEO On-Board CPLD JTAG Programmer (DirtyJTAG v2)
// & I2C-to-SPI Alphanumeric Terminal Controller (Slave 0x42)
// Target Board: Adafruit Feather RP2040 with USB Type A Host
// Arduino IDE / CLI Settings:
//   Board:     Adafruit Feather RP2040 USB Host (earlephilhower/arduino-pico)
//   USB Stack: Adafruit TinyUSB

#include <Arduino.h>
#include <Adafruit_TinyUSB.h>
#include <Wire.h>
#include "djtag_core.h"
#include "term_ring.h"
#include "term_vt100.h"
#include "spi_tft_dma.h"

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
static term::RingBuffer<4096> g_term_rx;

// Core 0 I2C Slave ISR: copy incoming ASCII/VT100 bytes into 4 KB SPSC ring buffer
static void on_i2c_receive(int /*num_bytes*/) {
  while (Wire1.available()) {
    g_term_rx.push(static_cast<uint8_t>(Wire1.read()));
  }
}

// Core 0 I2C Slave ISR: optional status read (0x85) -> free space in 16-byte units
static void on_i2c_request() {
  Wire1.write(g_term_rx.free_units_16());
}

// ---------------------------------------------------------------------------
// Core 0: TinyUSB DirtyJTAG v2 + Wire1 I2C Slave (0x42)
// ---------------------------------------------------------------------------
void setup() {
  // 1. Force all JTAG pins strictly Hi-Z before anything else
  g_engine.init();

  // 2. Initialize TinyUSB DirtyJTAG v2 vendor interface
  TinyUSBDevice.setID(djtag::VID, djtag::PID);
  TinyUSBDevice.setManufacturerDescriptor("AIM-65 NEO");
  TinyUSBDevice.setProductDescriptor("DirtyJTAG");
  usb_jtag.begin();

  // 3. Initialize Wire1 (GPIO2=SDA, GPIO3=SCL) as I2C Slave at 0x42
  Wire1.setSDA(term::PIN_I2C_SDA);
  Wire1.setSCL(term::PIN_I2C_SCL);
  Wire1.onReceive(on_i2c_receive);
  Wire1.onRequest(on_i2c_request);
  Wire1.begin(term::I2C_SLAVE_ADDR);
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

// ---------------------------------------------------------------------------
// Core 1: 80x24 VT100 Grid & SPI1 DMA TFT Renderer (Phase 4)
// Default panel: ILI9488 480x320 SPI (RGB666). Switch first arg to
// tft::PanelType::ST7796_480x320_RGB565 if using an ST7796S SPI TFT.
// ---------------------------------------------------------------------------
static term::Vt100Grid<80, 24> g_vt100;
static tft::SpiDmaDisplay g_display(tft::PanelType::ILI9488_480x320_RGB666, 32000000UL);

void setup1() {
  g_vt100.clear_screen();
  g_display.begin();
  const char *banner = "AIM-65 NEO SPI TERMINAL READY\r\n";
  for (size_t i = 0; banner[i] != '\0'; ++i) {
    g_vt100.feed(static_cast<uint8_t>(banner[i]));
  }
  g_display.render_screen(g_vt100, 80 * 24);
}

void loop1() {
  uint8_t ch = 0;
  size_t drained = 0;
  while (drained < 512 && g_term_rx.pop(ch)) {
    g_vt100.feed(ch);
    ++drained;
  }
  g_display.render_screen(g_vt100, 320);
  tight_loop_contents();
}
