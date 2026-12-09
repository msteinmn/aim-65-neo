#pragma once
#include <stddef.h>
#include <stdint.h>

namespace term {

static constexpr uint8_t PIN_SPI_MISO   = 8;    // Feather RP2040 MI (SPI1 RX)
static constexpr uint8_t PIN_LCD_CS_N   = 10;   // Feather RP2040 D10
static constexpr uint8_t PIN_LCD_DC     = 11;   // Feather RP2040 D11
static constexpr uint8_t PIN_LCD_RST_N  = 12;   // Feather RP2040 D12
static constexpr uint8_t PIN_LCD_BL     = 13;   // Feather RP2040 D13
static constexpr uint8_t PIN_SPI_SCK    = 14;   // Feather RP2040 SCK (SPI1 SCK)
static constexpr uint8_t PIN_SPI_MOSI   = 15;   // Feather RP2040 MO (SPI1 TX)

static constexpr int GLYPH_W = 6;
static constexpr int GLYPH_H = 12;

// Crisp 6x12 bitmap glyph table for ASCII 0x20..0x7E (12 rows/glyph, bits 7..2 used).
inline void glyph_rows_6x12(char ch, uint8_t out_rows[GLYPH_H]) {
  for (int r = 0; r < GLYPH_H; ++r) {
    out_rows[r] = 0x00;
  }
  unsigned char uc = static_cast<unsigned char>(ch);
  if (uc == ' ') {
    return;
  }
  switch (uc) {
    case '!':
      out_rows[1] = 0x20; out_rows[2] = 0x20; out_rows[3] = 0x20;
      out_rows[4] = 0x20; out_rows[5] = 0x20; out_rows[6] = 0x20;
      out_rows[7] = 0x20; out_rows[9] = 0x20;
      return;
    case '"':
      out_rows[1] = 0x50; out_rows[2] = 0x50; out_rows[3] = 0x50;
      return;
    case '#':
      out_rows[2] = 0x50; out_rows[3] = 0xF8; out_rows[4] = 0x50;
      out_rows[6] = 0x50; out_rows[7] = 0xF8; out_rows[8] = 0x50;
      return;
    case '$':
      out_rows[1] = 0x20; out_rows[2] = 0x78; out_rows[3] = 0xA0;
      out_rows[4] = 0x70; out_rows[5] = 0x28; out_rows[6] = 0xA8;
      out_rows[7] = 0x70; out_rows[8] = 0x20;
      return;
    case '%':
      out_rows[2] = 0xC8; out_rows[3] = 0xC8; out_rows[4] = 0x10;
      out_rows[5] = 0x20; out_rows[6] = 0x48; out_rows[7] = 0x48;
      return;
    case '&':
      out_rows[2] = 0x40; out_rows[3] = 0xA0; out_rows[4] = 0x40;
      out_rows[5] = 0xA8; out_rows[6] = 0x90; out_rows[7] = 0x68;
      return;
    case '\'':
      out_rows[1] = 0x20; out_rows[2] = 0x20; out_rows[3] = 0x40;
      return;
    case '(':
      out_rows[1] = 0x10; out_rows[2] = 0x20; out_rows[3] = 0x40;
      out_rows[4] = 0x40; out_rows[5] = 0x40; out_rows[6] = 0x40;
      out_rows[7] = 0x20; out_rows[8] = 0x10;
      return;
    case ')':
      out_rows[1] = 0x40; out_rows[2] = 0x20; out_rows[3] = 0x10;
      out_rows[4] = 0x10; out_rows[5] = 0x10; out_rows[6] = 0x10;
      out_rows[7] = 0x20; out_rows[8] = 0x40;
      return;
    case '*':
      out_rows[3] = 0x20; out_rows[4] = 0xA8; out_rows[5] = 0x70;
      out_rows[6] = 0xA8; out_rows[7] = 0x20;
      return;
    case '+':
      out_rows[3] = 0x20; out_rows[4] = 0x20; out_rows[5] = 0xF8;
      out_rows[6] = 0x20; out_rows[7] = 0x20;
      return;
    case ',':
      out_rows[7] = 0x20; out_rows[8] = 0x20; out_rows[9] = 0x40;
      return;
    case '-':
      out_rows[5] = 0xF8;
      return;
    case '.':
      out_rows[7] = 0x20; out_rows[8] = 0x20;
      return;
    case '/':
      out_rows[2] = 0x08; out_rows[3] = 0x10; out_rows[4] = 0x20;
      out_rows[5] = 0x40; out_rows[6] = 0x80;
      return;
    case '0':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x98;
      out_rows[5] = 0xA8; out_rows[6] = 0xC8; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case '1':
      out_rows[2] = 0x20; out_rows[3] = 0x60; out_rows[4] = 0x20;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[7] = 0x20;
      out_rows[8] = 0x70;
      return;
    case '2':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x08;
      out_rows[5] = 0x30; out_rows[6] = 0x40; out_rows[7] = 0x80;
      out_rows[8] = 0xF8;
      return;
    case '3':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x08;
      out_rows[5] = 0x30; out_rows[6] = 0x08; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case '4':
      out_rows[2] = 0x10; out_rows[3] = 0x30; out_rows[4] = 0x50;
      out_rows[5] = 0x90; out_rows[6] = 0xF8; out_rows[7] = 0x10;
      out_rows[8] = 0x10;
      return;
    case '5':
      out_rows[2] = 0xF8; out_rows[3] = 0x80; out_rows[4] = 0xF0;
      out_rows[5] = 0x08; out_rows[6] = 0x08; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case '6':
      out_rows[2] = 0x70; out_rows[3] = 0x80; out_rows[4] = 0x80;
      out_rows[5] = 0xF0; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case '7':
      out_rows[2] = 0xF8; out_rows[3] = 0x08; out_rows[4] = 0x10;
      out_rows[5] = 0x20; out_rows[6] = 0x40; out_rows[7] = 0x40;
      out_rows[8] = 0x40;
      return;
    case '8':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0x70; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case '9':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0x78; out_rows[6] = 0x08; out_rows[7] = 0x08;
      out_rows[8] = 0x70;
      return;
    case ':':
      out_rows[3] = 0x20; out_rows[4] = 0x20;
      out_rows[7] = 0x20; out_rows[8] = 0x20;
      return;
    case ';':
      out_rows[3] = 0x20; out_rows[4] = 0x20;
      out_rows[7] = 0x20; out_rows[8] = 0x20; out_rows[9] = 0x40;
      return;
    case '<':
      out_rows[3] = 0x10; out_rows[4] = 0x20; out_rows[5] = 0x40;
      out_rows[6] = 0x20; out_rows[7] = 0x10;
      return;
    case '=':
      out_rows[4] = 0xF8; out_rows[6] = 0xF8;
      return;
    case '>':
      out_rows[3] = 0x40; out_rows[4] = 0x20; out_rows[5] = 0x10;
      out_rows[6] = 0x20; out_rows[7] = 0x40;
      return;
    case '?':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x10;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[8] = 0x20;
      return;
    case '@':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0xB8;
      out_rows[5] = 0xA8; out_rows[6] = 0xB8; out_rows[7] = 0x80;
      out_rows[8] = 0x70;
      return;
    case 'A':
      out_rows[2] = 0x20; out_rows[3] = 0x50; out_rows[4] = 0x88;
      out_rows[5] = 0x88; out_rows[6] = 0xF8; out_rows[7] = 0x88;
      out_rows[8] = 0x88;
      return;
    case 'B':
      out_rows[2] = 0xF0; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0xF0; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0xF0;
      return;
    case 'C':
      out_rows[2] = 0x78; out_rows[3] = 0x88; out_rows[4] = 0x80;
      out_rows[5] = 0x80; out_rows[6] = 0x80; out_rows[7] = 0x88;
      out_rows[8] = 0x78;
      return;
    case 'D':
      out_rows[2] = 0xE0; out_rows[3] = 0x90; out_rows[4] = 0x88;
      out_rows[5] = 0x88; out_rows[6] = 0x88; out_rows[7] = 0x90;
      out_rows[8] = 0xE0;
      return;
    case 'E':
      out_rows[2] = 0xF8; out_rows[3] = 0x80; out_rows[4] = 0x80;
      out_rows[5] = 0xF0; out_rows[6] = 0x80; out_rows[7] = 0x80;
      out_rows[8] = 0xF8;
      return;
    case 'F':
      out_rows[2] = 0xF8; out_rows[3] = 0x80; out_rows[4] = 0x80;
      out_rows[5] = 0xF0; out_rows[6] = 0x80; out_rows[7] = 0x80;
      out_rows[8] = 0x80;
      return;
    case 'G':
      out_rows[2] = 0x78; out_rows[3] = 0x88; out_rows[4] = 0x80;
      out_rows[5] = 0x98; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x78;
      return;
    case 'H':
      out_rows[2] = 0x88; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0xF8; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x88;
      return;
    case 'I':
      out_rows[2] = 0x70; out_rows[3] = 0x20; out_rows[4] = 0x20;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[7] = 0x20;
      out_rows[8] = 0x70;
      return;
    case 'J':
      out_rows[2] = 0x38; out_rows[3] = 0x10; out_rows[4] = 0x10;
      out_rows[5] = 0x10; out_rows[6] = 0x90; out_rows[7] = 0x90;
      out_rows[8] = 0x60;
      return;
    case 'K':
      out_rows[2] = 0x88; out_rows[3] = 0x90; out_rows[4] = 0xA0;
      out_rows[5] = 0xC0; out_rows[6] = 0xA0; out_rows[7] = 0x90;
      out_rows[8] = 0x88;
      return;
    case 'L':
      out_rows[2] = 0x80; out_rows[3] = 0x80; out_rows[4] = 0x80;
      out_rows[5] = 0x80; out_rows[6] = 0x80; out_rows[7] = 0x80;
      out_rows[8] = 0xF8;
      return;
    case 'M':
      out_rows[2] = 0x88; out_rows[3] = 0xD8; out_rows[4] = 0xA8;
      out_rows[5] = 0xA8; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x88;
      return;
    case 'N':
      out_rows[2] = 0x88; out_rows[3] = 0xC8; out_rows[4] = 0xA8;
      out_rows[5] = 0x98; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x88;
      return;
    case 'O':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0x88; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case 'P':
      out_rows[2] = 0xF0; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0xF0; out_rows[6] = 0x80; out_rows[7] = 0x80;
      out_rows[8] = 0x80;
      return;
    case 'Q':
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0x88; out_rows[6] = 0xA8; out_rows[7] = 0x90;
      out_rows[8] = 0x68;
      return;
    case 'R':
      out_rows[2] = 0xF0; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0xF0; out_rows[6] = 0xA0; out_rows[7] = 0x90;
      out_rows[8] = 0x88;
      return;
    case 'S':
      out_rows[2] = 0x78; out_rows[3] = 0x88; out_rows[4] = 0x80;
      out_rows[5] = 0x70; out_rows[6] = 0x08; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case 'T':
      out_rows[2] = 0xF8; out_rows[3] = 0x20; out_rows[4] = 0x20;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[7] = 0x20;
      out_rows[8] = 0x20;
      return;
    case 'U':
      out_rows[2] = 0x88; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0x88; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x70;
      return;
    case 'V':
      out_rows[2] = 0x88; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0x88; out_rows[6] = 0x50; out_rows[7] = 0x50;
      out_rows[8] = 0x20;
      return;
    case 'W':
      out_rows[2] = 0x88; out_rows[3] = 0x88; out_rows[4] = 0x88;
      out_rows[5] = 0xA8; out_rows[6] = 0xA8; out_rows[7] = 0xD8;
      out_rows[8] = 0x88;
      return;
    case 'X':
      out_rows[2] = 0x88; out_rows[3] = 0x88; out_rows[4] = 0x50;
      out_rows[5] = 0x20; out_rows[6] = 0x50; out_rows[7] = 0x88;
      out_rows[8] = 0x88;
      return;
    case 'Y':
      out_rows[2] = 0x88; out_rows[3] = 0x88; out_rows[4] = 0x50;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[7] = 0x20;
      out_rows[8] = 0x20;
      return;
    case 'Z':
      out_rows[2] = 0xF8; out_rows[3] = 0x08; out_rows[4] = 0x10;
      out_rows[5] = 0x20; out_rows[6] = 0x40; out_rows[7] = 0x80;
      out_rows[8] = 0xF8;
      return;
    case '[':
      out_rows[1] = 0x70; out_rows[2] = 0x40; out_rows[3] = 0x40;
      out_rows[4] = 0x40; out_rows[5] = 0x40; out_rows[6] = 0x40;
      out_rows[7] = 0x40; out_rows[8] = 0x70;
      return;
    case '\\':
      out_rows[2] = 0x80; out_rows[3] = 0x40; out_rows[4] = 0x20;
      out_rows[5] = 0x10; out_rows[6] = 0x08;
      return;
    case ']':
      out_rows[1] = 0x70; out_rows[2] = 0x10; out_rows[3] = 0x10;
      out_rows[4] = 0x10; out_rows[5] = 0x10; out_rows[6] = 0x10;
      out_rows[7] = 0x10; out_rows[8] = 0x70;
      return;
    case '^':
      out_rows[2] = 0x20; out_rows[3] = 0x50; out_rows[4] = 0x88;
      return;
    case '_':
      out_rows[9] = 0xF8;
      return;
    case '`':
      out_rows[1] = 0x40; out_rows[2] = 0x20;
      return;
    case 'a':
      out_rows[4] = 0x70; out_rows[5] = 0x08; out_rows[6] = 0x78;
      out_rows[7] = 0x88; out_rows[8] = 0x78;
      return;
    case 'b':
      out_rows[2] = 0x80; out_rows[3] = 0x80; out_rows[4] = 0xF0;
      out_rows[5] = 0x88; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0xF0;
      return;
    case 'c':
      out_rows[4] = 0x78; out_rows[5] = 0x80; out_rows[6] = 0x80;
      out_rows[7] = 0x80; out_rows[8] = 0x78;
      return;
    case 'd':
      out_rows[2] = 0x08; out_rows[3] = 0x08; out_rows[4] = 0x78;
      out_rows[5] = 0x88; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x78;
      return;
    case 'e':
      out_rows[4] = 0x70; out_rows[5] = 0x88; out_rows[6] = 0xF8;
      out_rows[7] = 0x80; out_rows[8] = 0x70;
      return;
    case 'f':
      out_rows[2] = 0x38; out_rows[3] = 0x40; out_rows[4] = 0xF0;
      out_rows[5] = 0x40; out_rows[6] = 0x40; out_rows[7] = 0x40;
      out_rows[8] = 0x40;
      return;
    case 'g':
      out_rows[4] = 0x78; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x78; out_rows[8] = 0x08; out_rows[9] = 0x70;
      return;
    case 'h':
      out_rows[2] = 0x80; out_rows[3] = 0x80; out_rows[4] = 0xF0;
      out_rows[5] = 0x88; out_rows[6] = 0x88; out_rows[7] = 0x88;
      out_rows[8] = 0x88;
      return;
    case 'i':
      out_rows[2] = 0x20; out_rows[4] = 0x60; out_rows[5] = 0x20;
      out_rows[6] = 0x20; out_rows[7] = 0x20; out_rows[8] = 0x70;
      return;
    case 'j':
      out_rows[2] = 0x10; out_rows[4] = 0x30; out_rows[5] = 0x10;
      out_rows[6] = 0x10; out_rows[7] = 0x90; out_rows[8] = 0x90;
      out_rows[9] = 0x60;
      return;
    case 'k':
      out_rows[2] = 0x80; out_rows[3] = 0x80; out_rows[4] = 0x90;
      out_rows[5] = 0xA0; out_rows[6] = 0xC0; out_rows[7] = 0xA0;
      out_rows[8] = 0x90;
      return;
    case 'l':
      out_rows[2] = 0x60; out_rows[3] = 0x20; out_rows[4] = 0x20;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[7] = 0x20;
      out_rows[8] = 0x70;
      return;
    case 'm':
      out_rows[4] = 0xD0; out_rows[5] = 0xA8; out_rows[6] = 0xA8;
      out_rows[7] = 0xA8; out_rows[8] = 0x88;
      return;
    case 'n':
      out_rows[4] = 0xF0; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x88; out_rows[8] = 0x88;
      return;
    case 'o':
      out_rows[4] = 0x70; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x88; out_rows[8] = 0x70;
      return;
    case 'p':
      out_rows[4] = 0xF0; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0xF0; out_rows[8] = 0x80; out_rows[9] = 0x80;
      return;
    case 'q':
      out_rows[4] = 0x78; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x78; out_rows[8] = 0x08; out_rows[9] = 0x08;
      return;
    case 'r':
      out_rows[4] = 0xB0; out_rows[5] = 0xC8; out_rows[6] = 0x80;
      out_rows[7] = 0x80; out_rows[8] = 0x80;
      return;
    case 's':
      out_rows[4] = 0x78; out_rows[5] = 0x80; out_rows[6] = 0x70;
      out_rows[7] = 0x08; out_rows[8] = 0xF0;
      return;
    case 't':
      out_rows[3] = 0x40; out_rows[4] = 0xE0; out_rows[5] = 0x40;
      out_rows[6] = 0x40; out_rows[7] = 0x40; out_rows[8] = 0x30;
      return;
    case 'u':
      out_rows[4] = 0x88; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x88; out_rows[8] = 0x78;
      return;
    case 'v':
      out_rows[4] = 0x88; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x50; out_rows[8] = 0x20;
      return;
    case 'w':
      out_rows[4] = 0x88; out_rows[5] = 0x88; out_rows[6] = 0xA8;
      out_rows[7] = 0xA8; out_rows[8] = 0x50;
      return;
    case 'x':
      out_rows[4] = 0x88; out_rows[5] = 0x50; out_rows[6] = 0x20;
      out_rows[7] = 0x50; out_rows[8] = 0x88;
      return;
    case 'y':
      out_rows[4] = 0x88; out_rows[5] = 0x88; out_rows[6] = 0x88;
      out_rows[7] = 0x78; out_rows[8] = 0x08; out_rows[9] = 0x70;
      return;
    case 'z':
      out_rows[4] = 0xF8; out_rows[5] = 0x10; out_rows[6] = 0x20;
      out_rows[7] = 0x40; out_rows[8] = 0xF8;
      return;
    case '{':
      out_rows[1] = 0x30; out_rows[2] = 0x40; out_rows[3] = 0x40;
      out_rows[4] = 0x80; out_rows[5] = 0x40; out_rows[6] = 0x40;
      out_rows[7] = 0x40; out_rows[8] = 0x30;
      return;
    case '|':
      out_rows[1] = 0x20; out_rows[2] = 0x20; out_rows[3] = 0x20;
      out_rows[4] = 0x20; out_rows[6] = 0x20; out_rows[7] = 0x20;
      out_rows[8] = 0x20; out_rows[9] = 0x20;
      return;
    case '}':
      out_rows[1] = 0xC0; out_rows[2] = 0x20; out_rows[3] = 0x20;
      out_rows[4] = 0x10; out_rows[5] = 0x20; out_rows[6] = 0x20;
      out_rows[7] = 0x20; out_rows[8] = 0xC0;
      return;
    case '~':
      out_rows[4] = 0x50; out_rows[5] = 0xA8;
      return;
    default:
      out_rows[2] = 0x70; out_rows[3] = 0x88; out_rows[4] = 0x10;
      out_rows[5] = 0x20; out_rows[6] = 0x20; out_rows[8] = 0x20;
      return;
  }
}

struct Cell {
  char ch = ' ';
  bool inverse = false;
  bool dirty = true;
};

// Ring-indexed VT100 grid so O(Cols) newline scrolling pairs directly with TFT
// hardware vertical scrolling (VSCRDEF / VSCRSADD) instead of redrawing 1,920 cells.
template <size_t Cols = 80, size_t Rows = 24>
class Vt100Grid {
  static_assert(Cols > 0 && Rows > 0, "Grid dimensions must be positive");

 public:
  static constexpr size_t kCols = Cols;
  static constexpr size_t kRows = Rows;

  Vt100Grid() { clear_screen(); }

  void clear_screen() {
    top_phys_row_ = 0;
    scroll_dirty_ = true;
    for (size_t pr = 0; pr < Rows; ++pr) {
      for (size_t c = 0; c < Cols; ++c) {
        cells_[pr][c] = Cell{' ', false, true};
      }
    }
    cursor_row_ = 0;
    cursor_col_ = 0;
    inverse_ = false;
    state_ = State::kNormal;
    csi_len_ = 0;
  }

  void feed(uint8_t byte) {
    uint8_t b = byte & 0x7F;
    if (state_ == State::kNormal) {
      handle_normal(b);
    } else if (state_ == State::kEsc) {
      if (b == '[') {
        state_ = State::kCsi;
        csi_len_ = 0;
        for (size_t i = 0; i < sizeof(csi_buf_); ++i) {
          csi_buf_[i] = 0;
        }
      } else {
        state_ = State::kNormal;
        handle_normal(b);
      }
    } else if (state_ == State::kCsi) {
      if (b >= 0x40 && b <= 0x7E) {
        csi_buf_[csi_len_] = '\0';
        exec_csi(static_cast<char>(b));
        state_ = State::kNormal;
        csi_len_ = 0;
      } else if (csi_len_ + 1 < sizeof(csi_buf_)) {
        csi_buf_[csi_len_++] = static_cast<char>(b);
      }
    }
  }

  // Logical row access (0 = top visible line, Rows-1 = bottom visible line)
  const Cell &cell(size_t logical_r, size_t c) const {
    return cells_[phys_row(logical_r)][c];
  }

  Cell &cell_mut(size_t logical_r, size_t c) {
    return cells_[phys_row(logical_r)][c];
  }

  // Physical GRAM row access (0..Rows-1 in TFT frame memory)
  Cell &phys_cell_mut(size_t phys_r, size_t c) { return cells_[phys_r][c]; }
  size_t phys_row(size_t logical_r) const { return (top_phys_row_ + logical_r) % Rows; }
  size_t top_phys_row() const { return top_phys_row_; }

  bool consume_scroll_dirty() {
    bool was = scroll_dirty_;
    scroll_dirty_ = false;
    return was;
  }

  size_t cursor_row() const { return cursor_row_; }
  size_t cursor_col() const { return cursor_col_; }
  bool inverse() const { return inverse_; }

 private:
  enum class State { kNormal, kEsc, kCsi };

  void mark_cell_dirty(size_t logical_r, size_t c) {
    if (logical_r < Rows && c < Cols) {
      cells_[phys_row(logical_r)][c].dirty = true;
    }
  }

  // O(Cols) ring scroll: recycle old top physical row as new blank bottom row
  void scroll_up_one() {
    const size_t recycled_phys = top_phys_row_;
    top_phys_row_ = (top_phys_row_ + 1u) % Rows;
    scroll_dirty_ = true;
    for (size_t c = 0; c < Cols; ++c) {
      cells_[recycled_phys][c] = Cell{' ', false, true};
    }
  }

  void line_feed() {
    if (cursor_row_ + 1 < Rows) {
      ++cursor_row_;
    } else {
      scroll_up_one();
    }
  }

  void clear_line_range(size_t logical_r, size_t start_c, size_t end_c_excl) {
    if (logical_r >= Rows) return;
    if (end_c_excl > Cols) end_c_excl = Cols;
    const size_t pr = phys_row(logical_r);
    for (size_t c = start_c; c < end_c_excl; ++c) {
      cells_[pr][c] = Cell{' ', false, true};
    }
  }

  void handle_normal(uint8_t b) {
    switch (b) {
      case 0x1B:  // ESC
        state_ = State::kEsc;
        break;
      case 0x08:  // BS
        if (cursor_col_ > 0) {
          --cursor_col_;
        }
        break;
      case 0x09: {  // TAB (8-col stops)
        size_t next_tab = ((cursor_col_ / 8u) + 1u) * 8u;
        cursor_col_ = (next_tab < Cols) ? next_tab : (Cols - 1u);
        break;
      }
      case 0x0A:  // LF
        line_feed();
        break;
      case 0x0C:  // FF (clear screen & home)
        clear_screen();
        break;
      case 0x0D:  // CR
        cursor_col_ = 0;
        break;
      default:
        if (b >= 0x20 && b <= 0x7E) {
          if (cursor_col_ >= Cols) {
            cursor_col_ = 0;
            line_feed();
          }
          Cell &dst = cells_[phys_row(cursor_row_)][cursor_col_];
          dst.ch = static_cast<char>(b);
          dst.inverse = inverse_;
          dst.dirty = true;
          ++cursor_col_;
        }
        break;
    }
  }

  void parse_csi_params(int &p1, int &p2, bool &has_p1, bool &has_p2) const {
    p1 = 0;
    p2 = 0;
    has_p1 = false;
    has_p2 = false;
    size_t idx = 0;
    while (idx < csi_len_ && csi_buf_[idx] >= '0' && csi_buf_[idx] <= '9') {
      has_p1 = true;
      p1 = (p1 * 10) + (csi_buf_[idx] - '0');
      ++idx;
    }
    if (idx < csi_len_ && csi_buf_[idx] == ';') {
      ++idx;
      while (idx < csi_len_ && csi_buf_[idx] >= '0' && csi_buf_[idx] <= '9') {
        has_p2 = true;
        p2 = (p2 * 10) + (csi_buf_[idx] - '0');
        ++idx;
      }
    }
  }

  void exec_csi(char cmd) {
    int p1 = 0, p2 = 0;
    bool has_p1 = false, has_p2 = false;
    parse_csi_params(p1, p2, has_p1, has_p2);

    switch (cmd) {
      case 'H':
      case 'f': {
        size_t r = has_p1 && p1 > 0 ? static_cast<size_t>(p1 - 1) : 0u;
        size_t c = has_p2 && p2 > 0 ? static_cast<size_t>(p2 - 1) : 0u;
        cursor_row_ = (r < Rows) ? r : (Rows - 1u);
        cursor_col_ = (c < Cols) ? c : (Cols - 1u);
        break;
      }
      case 'J': {
        int mode = has_p1 ? p1 : 0;
        if (mode == 2) {
          clear_screen();
        } else if (mode == 0) {
          clear_line_range(cursor_row_, cursor_col_, Cols);
          for (size_t r = cursor_row_ + 1; r < Rows; ++r) {
            clear_line_range(r, 0, Cols);
          }
        } else if (mode == 1) {
          for (size_t r = 0; r < cursor_row_; ++r) {
            clear_line_range(r, 0, Cols);
          }
          clear_line_range(cursor_row_, 0, cursor_col_ + 1);
        }
        break;
      }
      case 'K': {
        int mode = has_p1 ? p1 : 0;
        if (mode == 0) {
          clear_line_range(cursor_row_, cursor_col_, Cols);
        } else if (mode == 1) {
          clear_line_range(cursor_row_, 0, cursor_col_ + 1);
        } else if (mode == 2) {
          clear_line_range(cursor_row_, 0, Cols);
        }
        break;
      }
      case 'A': {
        size_t n = has_p1 && p1 > 0 ? static_cast<size_t>(p1) : 1u;
        cursor_row_ = (cursor_row_ > n) ? (cursor_row_ - n) : 0u;
        break;
      }
      case 'B': {
        size_t n = has_p1 && p1 > 0 ? static_cast<size_t>(p1) : 1u;
        cursor_row_ = (cursor_row_ + n < Rows) ? (cursor_row_ + n) : (Rows - 1u);
        break;
      }
      case 'C': {
        size_t n = has_p1 && p1 > 0 ? static_cast<size_t>(p1) : 1u;
        cursor_col_ = (cursor_col_ + n < Cols) ? (cursor_col_ + n) : (Cols - 1u);
        break;
      }
      case 'D': {
        size_t n = has_p1 && p1 > 0 ? static_cast<size_t>(p1) : 1u;
        cursor_col_ = (cursor_col_ > n) ? (cursor_col_ - n) : 0u;
        break;
      }
      case 'm': {
        int attr = has_p1 ? p1 : 0;
        if (attr == 0) {
          inverse_ = false;
        } else if (attr == 7) {
          inverse_ = true;
        }
        break;
      }
      default:
        break;
    }
    (void)has_p2;
    mark_cell_dirty(cursor_row_, cursor_col_);
  }

  Cell cells_[Rows][Cols];
  size_t top_phys_row_ = 0;
  bool scroll_dirty_ = true;
  size_t cursor_row_ = 0;
  size_t cursor_col_ = 0;
  bool inverse_ = false;
  State state_ = State::kNormal;
  char csi_buf_[24] = {};
  size_t csi_len_ = 0;
};

} // namespace term
