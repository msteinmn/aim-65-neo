#pragma once
#include <stddef.h>
#include <stdint.h>
#include "term_vt100.h"

#if defined(ARDUINO_ARCH_RP2040)
#include <Arduino.h>
#include "hardware/dma.h"
#include "hardware/gpio.h"
#include "hardware/spi.h"
#endif

namespace tft {

enum class PanelType : uint8_t {
  // ILI9488 480x320 over 4-wire SPI REQUIRES 18-bit RGB666 (0x3A = 0x66, 3 bytes/px).
  ILI9488_480x320_RGB666 = 0,
  // ST7796S 480x320 (or ILI9341/ST7789) supports 16-bit RGB565 (0x3A = 0x55, 2 bytes/px).
  ST7796_480x320_RGB565  = 1,
};

struct Rgb888 {
  uint8_t r;
  uint8_t g;
  uint8_t b;
};

static constexpr Rgb888 COLOR_BG_DEFAULT = {0x08, 0x0C, 0x14};  // Deep slate
static constexpr Rgb888 COLOR_FG_DEFAULT = {0x33, 0xFF, 0x88};  // Phosphor green

static constexpr uint16_t pack_rgb565(Rgb888 c) {
  return static_cast<uint16_t>(((c.r & 0xF8u) << 8) | ((c.g & 0xFCu) << 3) | (c.b >> 3));
}

#if defined(ARDUINO_ARCH_RP2040)

class SpiDmaDisplay {
 public:
  static constexpr uint16_t kPanelW      = 480;
  static constexpr uint16_t kPanelH      = 320;
  static constexpr uint16_t kScrollH     = 24 * term::GLYPH_H;         // 288 px (24 rows)
  static constexpr uint16_t kBottomFixH  = kPanelH - kScrollH;         // 32 px fixed bottom margin
  static constexpr size_t   kGlyphPixels = term::GLYPH_W * term::GLYPH_H;
  static constexpr size_t   kMaxGlyphBytes = kGlyphPixels * 3u;        // 216 B (RGB666) or 144 B (RGB565)

  SpiDmaDisplay(PanelType panel = PanelType::ILI9488_480x320_RGB666,
                uint32_t baud_hz = 24000000UL,
                Rgb888 fg = COLOR_FG_DEFAULT,
                Rgb888 bg = COLOR_BG_DEFAULT)
      : panel_(panel),
        baud_hz_(baud_hz),
        fg_(fg),
        bg_(bg),
        dma_tx_chan_(-1),
        hw_scroll_enabled_(false) {}

  bool begin() {
    spi_init(spi1, baud_hz_);
    spi_set_format(spi1, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST);

    gpio_set_function(term::PIN_SPI_SCK, GPIO_FUNC_SPI);
    gpio_set_function(term::PIN_SPI_MOSI, GPIO_FUNC_SPI);
    gpio_set_function(term::PIN_SPI_MISO, GPIO_FUNC_SPI);

    gpio_init(term::PIN_LCD_CS_N);
    gpio_set_dir(term::PIN_LCD_CS_N, GPIO_OUT);
    gpio_put(term::PIN_LCD_CS_N, 1);

    gpio_init(term::PIN_LCD_DC);
    gpio_set_dir(term::PIN_LCD_DC, GPIO_OUT);
    gpio_put(term::PIN_LCD_DC, 1);

    gpio_init(term::PIN_LCD_RST_N);
    gpio_set_dir(term::PIN_LCD_RST_N, GPIO_OUT);
    gpio_put(term::PIN_LCD_RST_N, 1);

    gpio_init(term::PIN_LCD_BL);
    gpio_set_dir(term::PIN_LCD_BL, GPIO_OUT);
    gpio_put(term::PIN_LCD_BL, 1);

    dma_tx_chan_ = dma_claim_unused_channel(true);
    dma_cfg_ = dma_channel_get_default_config(dma_tx_chan_);
    channel_config_set_transfer_data_size(&dma_cfg_, DMA_SIZE_8);
    channel_config_set_read_increment(&dma_cfg_, true);
    channel_config_set_write_increment(&dma_cfg_, false);
    channel_config_set_dreq(&dma_cfg_, spi_get_dreq(spi1, true));

    reset_panel();
    init_panel();
    clear_full_panel_bg();
    configure_hw_scroll();
    return true;
  }

  template <size_t Cols, size_t Rows>
  void render_dirty(term::Vt100Grid<Cols, Rows> &grid, size_t max_cells_per_step = 256) {
    // 1. Update TFT hardware scroll start address if a newline scroll occurred
    if (hw_scroll_enabled_ && grid.consume_scroll_dirty()) {
      set_scroll_start(static_cast<uint16_t>(grid.top_phys_row() * term::GLYPH_H));
    }

    // 2. Blit dirty physical cells directly to their GRAM slot
    size_t updated = 0;
    for (size_t pr = 0; pr < Rows && updated < max_cells_per_step; ++pr) {
      for (size_t c = 0; c < Cols && updated < max_cells_per_step; ++c) {
        term::Cell &cell = grid.phys_cell_mut(pr, c);
        if (!cell.dirty) continue;
        blit_phys_cell(pr, c, cell.ch, cell.inverse);
        cell.dirty = false;
        ++updated;
      }
    }
  }

 private:
  void cs_low() { gpio_put(term::PIN_LCD_CS_N, 0); }
  void cs_high() { gpio_put(term::PIN_LCD_CS_N, 1); }
  void dc_cmd() { gpio_put(term::PIN_LCD_DC, 0); }
  void dc_data() { gpio_put(term::PIN_LCD_DC, 1); }

  void dma_write_bytes(const uint8_t *src, size_t len) {
    if (len == 0) return;
    if (dma_tx_chan_ < 0 || len < 32u) {
      spi_write_blocking(spi1, src, len);
      while (spi_is_busy(spi1)) {
        tight_loop_contents();
      }
      return;
    }
    size_t offset = 0;
    while (offset < len) {
      size_t chunk = len - offset;
      if (chunk > 0xFFFFu) chunk = 0xFFFFu;
      dma_channel_configure(
          dma_tx_chan_,
          &dma_cfg_,
          &spi_get_hw(spi1)->dr,
          src + offset,
          static_cast<uint32_t>(chunk),
          true);
      dma_channel_wait_for_finish_blocking(dma_tx_chan_);
      offset += chunk;
    }
    while (spi_is_busy(spi1)) {
      tight_loop_contents();
    }
  }

  void write_cmd(uint8_t cmd) {
    cs_low();
    dc_cmd();
    dma_write_bytes(&cmd, 1);
    cs_high();
  }

  void write_data(const uint8_t *data, size_t len) {
    cs_low();
    dc_data();
    dma_write_bytes(data, len);
    cs_high();
  }

  void reset_panel() {
    gpio_put(term::PIN_LCD_RST_N, 0);
    delay(20);
    gpio_put(term::PIN_LCD_RST_N, 1);
    delay(120);
  }

  void init_panel() {
    write_cmd(0x01);  // SWRESET
    delay(120);
    write_cmd(0x11);  // SLPOUT
    delay(120);

    // Interface Pixel Format (0x3A): 0x66 for ILI9488 SPI (18-bit), 0x55 for ST7796S (16-bit)
    uint8_t pixfmt = (panel_ == PanelType::ILI9488_480x320_RGB666) ? 0x66 : 0x55;
    write_cmd(0x3A);
    write_data(&pixfmt, 1);

    // Landscape 480x320 MADCTL (MV=1, MX=1, BGR=1 -> 0x68)
    uint8_t madctl = 0x68;
    write_cmd(0x36);
    write_data(&madctl, 1);

    write_cmd(0x29);  // DISPON
    delay(20);
  }

  // Note: On 320x480 controllers in MV=1 landscape mode, hardware VSCRDEF (0x33) scrolls along the
  // native 480-pixel gate axis (horizontal in landscape), NOT the 320-pixel vertical axis.
  // Keep hw_scroll_enabled_ = false in MV=1 landscape and map logical->physical cleanly; if a portrait
  // panel is used in future, VSCRDEF/VSCRSADD can be enabled here.
  void configure_hw_scroll() {
    hw_scroll_enabled_ = false;
  }

  void set_scroll_start(uint16_t y_px) {
    uint8_t buf[2] = {static_cast<uint8_t>(y_px >> 8), static_cast<uint8_t>(y_px & 0xFF)};
    write_cmd(0x37);  // VSCRSADD
    write_data(buf, sizeof(buf));
  }

  void set_window(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
    uint8_t col_buf[4] = {
        static_cast<uint8_t>(x0 >> 8),
        static_cast<uint8_t>(x0 & 0xFF),
        static_cast<uint8_t>(x1 >> 8),
        static_cast<uint8_t>(x1 & 0xFF),
    };
    write_cmd(0x2A);  // CASET
    write_data(col_buf, sizeof(col_buf));

    uint8_t row_buf[4] = {
        static_cast<uint8_t>(y0 >> 8),
        static_cast<uint8_t>(y0 & 0xFF),
        static_cast<uint8_t>(y1 >> 8),
        static_cast<uint8_t>(y1 & 0xFF),
    };
    write_cmd(0x2B);  // RASET
    write_data(row_buf, sizeof(row_buf));

    write_cmd(0x2C);  // RAMWR
  }

  // Clear entire 480x320 GRAM (including bottom 32-px margin rows 288..319) on boot
  void clear_full_panel_bg() {
    uint8_t line_buf[kPanelW * 3u];
    size_t line_bytes = 0;
    if (panel_ == PanelType::ILI9488_480x320_RGB666) {
      for (size_t x = 0; x < kPanelW; ++x) {
        line_buf[line_bytes++] = bg_.r & 0xFCu;
        line_buf[line_bytes++] = bg_.g & 0xFCu;
        line_buf[line_bytes++] = bg_.b & 0xFCu;
      }
    } else {
      const uint16_t px = pack_rgb565(bg_);
      for (size_t x = 0; x < kPanelW; ++x) {
        line_buf[line_bytes++] = static_cast<uint8_t>(px >> 8);
        line_buf[line_bytes++] = static_cast<uint8_t>(px & 0xFF);
      }
    }
    set_window(0, 0, kPanelW - 1u, kPanelH - 1u);
    cs_low();
    dc_data();
    for (uint16_t y = 0; y < kPanelH; ++y) {
      dma_write_bytes(line_buf, line_bytes);
    }
    cs_high();
  }

 public:
  // Landscape MV=1 renderer: tracks previous screen characters to skip unchanged cells on scroll!
  template <size_t Cols, size_t Rows>
  void render_screen(term::Vt100Grid<Cols, Rows> &grid, size_t max_cells_per_step = 320) {
    const bool scrolled = grid.consume_scroll_dirty();
    size_t updated = 0;
    for (size_t lr = 0; lr < Rows && updated < max_cells_per_step; ++lr) {
      for (size_t c = 0; c < Cols && updated < max_cells_per_step; ++c) {
        term::Cell &cell = grid.cell_mut(lr, c);
        ShadowCell &sh = shadow_[lr][c];
        const bool differs = !sh.valid || (sh.ch != cell.ch) || (sh.inverse != cell.inverse);
        if (!cell.dirty && !(scrolled && differs)) {
          continue;
        }
        if (differs || cell.dirty) {
          blit_phys_cell(lr, c, cell.ch, cell.inverse);
          sh.ch = cell.ch;
          sh.inverse = cell.inverse;
          sh.valid = true;
          ++updated;
        }
        cell.dirty = false;
      }
    }
    if (scrolled && updated >= max_cells_per_step) {
      // More scrolled cells remain for the next loop1() slice; keep pass active
      pending_scroll_sync_ = true;
    } else if (pending_scroll_sync_) {
      // Continue syncing remaining rows after a scroll
      for (size_t lr = 0; lr < Rows && updated < max_cells_per_step; ++lr) {
        for (size_t c = 0; c < Cols && updated < max_cells_per_step; ++c) {
          term::Cell &cell = grid.cell_mut(lr, c);
          ShadowCell &sh = shadow_[lr][c];
          if (!sh.valid || sh.ch != cell.ch || sh.inverse != cell.inverse) {
            blit_phys_cell(lr, c, cell.ch, cell.inverse);
            sh.ch = cell.ch;
            sh.inverse = cell.inverse;
            sh.valid = true;
            ++updated;
          }
        }
      }
      if (updated < max_cells_per_step) {
        pending_scroll_sync_ = false;
      }
    }
  }

 private:
  struct ShadowCell {
    char ch = '\0';
    bool inverse = false;
    bool valid = false;
  };

  void blit_phys_cell(size_t row, size_t col, char ch, bool inverse) {
    uint8_t glyph[term::GLYPH_H];
    term::glyph_rows_6x12(ch, glyph);

    const Rgb888 on_c  = inverse ? bg_ : fg_;
    const Rgb888 off_c = inverse ? fg_ : bg_;

    size_t idx = 0;
    if (panel_ == PanelType::ILI9488_480x320_RGB666) {
      for (int r = 0; r < term::GLYPH_H; ++r) {
        uint8_t bits = glyph[r];
        for (int c = 0; c < term::GLYPH_W; ++c) {
          const Rgb888 &px = ((bits & (0x80u >> c)) != 0) ? on_c : off_c;
          px_buf_[idx++] = px.r & 0xFCu;
          px_buf_[idx++] = px.g & 0xFCu;
          px_buf_[idx++] = px.b & 0xFCu;
        }
      }
    } else {
      const uint16_t on565  = pack_rgb565(on_c);
      const uint16_t off565 = pack_rgb565(off_c);
      for (int r = 0; r < term::GLYPH_H; ++r) {
        uint8_t bits = glyph[r];
        for (int c = 0; c < term::GLYPH_W; ++c) {
          uint16_t px = ((bits & (0x80u >> c)) != 0) ? on565 : off565;
          px_buf_[idx++] = static_cast<uint8_t>(px >> 8);
          px_buf_[idx++] = static_cast<uint8_t>(px & 0xFF);
        }
      }
    }

    uint16_t x0 = static_cast<uint16_t>(col * term::GLYPH_W);
    uint16_t y0 = static_cast<uint16_t>(row * term::GLYPH_H);
    uint16_t x1 = static_cast<uint16_t>(x0 + term::GLYPH_W - 1u);
    uint16_t y1 = static_cast<uint16_t>(y0 + term::GLYPH_H - 1u);

    set_window(x0, y0, x1, y1);
    write_data(px_buf_, idx);
  }

  PanelType panel_;
  uint32_t baud_hz_;
  Rgb888 fg_;
  Rgb888 bg_;
  int dma_tx_chan_;
  dma_channel_config dma_cfg_{};
  bool hw_scroll_enabled_;
  bool pending_scroll_sync_ = false;
  ShadowCell shadow_[24][80];
  uint8_t px_buf_[kMaxGlyphBytes] = {};
};

#else

class SpiDmaDisplay {
 public:
  explicit SpiDmaDisplay(PanelType = PanelType::ILI9488_480x320_RGB666,
                         uint32_t = 24000000UL,
                         Rgb888 = COLOR_FG_DEFAULT,
                         Rgb888 = COLOR_BG_DEFAULT) {}
  bool begin() { return true; }
  template <size_t Cols, size_t Rows>
  void render_screen(term::Vt100Grid<Cols, Rows> &grid, size_t max_cells_per_step = 320) {
    (void)grid.consume_scroll_dirty();
    size_t updated = 0;
    for (size_t r = 0; r < Rows && updated < max_cells_per_step; ++r) {
      for (size_t c = 0; c < Cols && updated < max_cells_per_step; ++c) {
        if (grid.cell_mut(r, c).dirty) {
          grid.cell_mut(r, c).dirty = false;
          ++updated;
        }
      }
    }
  }
};

#endif

} // namespace tft
