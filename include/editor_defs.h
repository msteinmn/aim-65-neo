#ifndef EDITOR_DEFS_H
#define EDITOR_DEFS_H

/* Terminal geometry */
ROWS                .equ 24
COLS                .equ 80

/* Reserve row 21 for status bar, rows 22-23 for shortcut hint bars */
TEXT_ROWS           .equ 21
STATUS_ROW          .equ 21
HELP_ROW_1          .equ 22
HELP_ROW_2          .equ 23

SAMPLE_LINES        .equ 3
TAB_WIDTH           .equ 4           /* 4-space tab stops */

/* ASCII characters */
ASCII_BELL          .equ 0x07
ASCII_BS            .equ 0x08
ASCII_TAB           .equ 0x0009
ASCII_LF            .equ 0x0A
ASCII_CR            .equ 0x0D
ASCII_ESC           .equ 0x1B
ASCII_SPACE         .equ 0x20
ASCII_DEL           .equ 0x7F
ASCII_SUB           .equ 0x001A      /* CP/M / SD-DOS EOF ($1A) */

ASCII_PRINT_MIN     .equ 0x20
ASCII_PRINT_MAX     .equ 0x7E

/* Control keys */
KEY_CTRL_A          .equ 0x01
KEY_CTRL_B          .equ 0x02
KEY_CTRL_D          .equ 0x04
KEY_CTRL_E          .equ 0x05
KEY_CTRL_F          .equ 0x06
KEY_CTRL_L          .equ 0x0C
KEY_CTRL_X          .equ 0x18
KEY_CTRL_V          .equ 0x0016
KEY_CTRL_Y          .equ 0x0019
KEY_PGUP            .equ 0x0104
KEY_PGDN            .equ 0x0105
KEY_CTRL_K          .equ 0x000B
KEY_CTRL_U          .equ 0x0015
KEY_COPY_LINE       .equ 0x0106
KEY_CTRL_C          .equ 0x0003
KEY_CTRL_W          .equ 0x0017
KEY_CTRL_BACKSLASH  .equ 0x001C
KEY_CTRL_UNDERSCORE .equ 0x001F
KEY_GOTO_LINE       .equ 0x0107

KEY_CTRL_O          .equ 0x000F
KEY_CTRL_R          .equ 0x0012

SD_DOS_BANK         .equ 0x03        /* Bank holding AIM-65-SD-DOS */

/* Virtual keys (decoded ANSI escape sequences, > $00FF) */
KEY_UP              .equ 0x0100
KEY_DOWN            .equ 0x0101
KEY_RIGHT           .equ 0x0102
KEY_LEFT            .equ 0x0103

FILENAME_MAX_LEN    .equ 12          /* 11 chars + NUL */

/* Multi-bank packed text buffer: Bank $07 (40 KB) + Banks $08..$1F (64 KB each) */
FIRST_TEXT_BANK     .equ 0x07
LAST_TEXT_BANK      .equ 0x1E
TEXT_BASE_OFFSET    .equ 0x0000
BANK7_LIMIT         .equ 0xA000      /* Bank $07 RAM ends at $079FFF */
EXT_BANK_LIMIT      .equ 0xFF00      /* Banks $08..$1F use full 64 KB */

MAX_LINES           .equ 8192        /* Up to 8,192 lines (24 KB line_table in Bank $06) */
MAX_LINE_LEN        .equ 250         /* Max characters per line (1-byte length prefix) */

#endif
