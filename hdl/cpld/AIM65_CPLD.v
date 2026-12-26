`timescale 1ns/1ps

/*
================================================================================
AIM-65 NEO CPLD CONTROLLER — LINEAR 2.5 MB ARCHITECTURE (Rev E.0)
TARGET DEVICE: Altera MAX II EPM570T100C5 (TQFP-100)
MASTER CLOCK : 16 MHz OSCIN -> 8 / 4 / 2 / 1 MHz SYS_PH2
================================================================================
Memory Map (Flat Native Address Space, BA0-BA2 wired directly to A16-A18):
  - $000000-$1FFFFF (Banks $00-$1F): 2 MB Linear SRAM (4 x 512 KB, BA[4:3]=CS)
  - $200000-$27FFFF (Banks $20-$27): 512 KB Linear Flash (SST39VF040, auto-wait @ 8 MHz)
  - $280000-$FFFFFF                : Unmapped (bus floats / reads $FF)

Bank $00 Overlays (Bank $00 / Emulation Mode ONLY — NOT mirrored to Banks $01+):
  - $00A000-$00A03F : Config Reg 1 (W, Native & Emu):
                        D[0] = RAM_EN_E000 (0=Read Flash $20E000, 1=Read SRAM)
                        D[1] = MON_WP      (1=Write-protect $00E000-$00FFFF SRAM)
  - $00A040-$00A07F : Config Reg 2 (W, Native & Emu):
                        D[0] = FLASH_WR_EN (1=Allow writes to $200000-$27FFFF)
                        D[1] = STEP_NMI_EN (1=NMI single-step in $0000-$9FFF)
                        D[2] = BRK_TRAP_EN (1=Halt SYS_PH2 on BRK opcode fetch)
                        D[3] = SLOW_MODE_EN(1=1 Hz clock in Emu $0000-$9FFF)
  - $00A080-$00A0BF : CH9350 Keyboard Buffer (R, 115200 baud @ 16 MHz)
  - $00A0E0-$00A0E7 : Shared SPI Master (SD Card + SPI RTC):
                        $A0E0 = SPI_DATA   (R: pop RX, W: push TX)
                        $A0E1 = SPI_STAT/CTL
                                W: D[0]=EN, D[1]=CS, D[2]|D[3]=CLR_ERR, D[4]=FLUSH,
                                   D[5]=DEV_SEL (0=SD_CS_N, 1=RTC_CS_N),
                                   D[6]=CPHA (0=Mode 0 SD/PCF2129, 1=Mode 1 DS3234)
                        $A0E2 = SPI_CLK_DIV (default 19 -> 400 kHz @ 16 MHz)
                        $A0E3 = SPI_FIFO_COUNT
                        $A0E4-$A0E5 = SPI_STREAM (16-bit auto-wait stream window)
  - $00A800-$00A83F : VIA 1 (U10, W65C22S)
  - $00A840-$00A87F : Teensy 4.1 FPU / Expansion (T_CS_N)
  - $00A880-$00A8BF : Pico 2 W Co-Processor (COPROC_CS_N, ungated for 8 MHz PIO)
  - $00A900-$00A9FF : Dual UART (XR68M752)
  - $00E000-$00FFFF : Cold-Boot Overlay (reads Flash $20E000 while RAM_EN_E000=0,
                      writes pass through to Bank $00 SRAM while MON_WP=0)
================================================================================
*/

module AIM65_control_4D #(
    parameter [23:0] SLOW_HALF_TICKS = 24'd7_999_999 // 0.5 s @ 16 MHz OSCIN
) (
    // System Clock & Reset
    input  wire        OSCIN,       // 16 MHz Master Oscillator (Global Clock PIN_12)
    input  wire        RST_REQ_N,   // Active-low reset request

    // Operator Controls
    input  wire        STEP_BTN,    // Single Step Button, active high, externally debounced
    input  wire        MODE_SEL,    // RUN/PULSE DIP Switch, high = single-step
    input  wire        CKSEL0,      // Clock Divider Select Bit 0
    input  wire        CKSEL1,      // Clock Divider Select Bit 1

    // CPU Bus Status Inputs
    input  wire        VPA,         // Valid Program Address
    input  wire        VDA,         // Valid Data Address
    input  wire        RDY,         // CPU Ready Signal (wired-AND with Teensy + Pico)
    input  wire        RWB,         // Read/Write Bar
    input  wire        E_FLAG,      // Emulation Flag (1=Legacy, 0=Native)

    // Data Bus (bidirectional for SPI/KBD register reads)
    inout  wire [7:0]  D,           // CPU Data Bus D0-D7

    // Address Bus Inputs (A0-A15)
    input  wire        A0,
    input  wire        A1,
    input  wire        A2,
    input  wire        A3,
    input  wire        A4,
    input  wire        A5,
    input  wire        A6,
    input  wire        A7,
    input  wire        A8,
    input  wire        A9,
    input  wire        A10,
    input  wire        A11,
    input  wire        A12,
    input  wire        A13,
    input  wire        A14,
    input  wire        A15,

    // Bus Arbitration (Teensy Flash Programmer Handshake)
    input  wire        BUS_REQ_N,   // Open-Collector Request
    output wire        BUS_ACK_N,   // Grant (Active Low)

    // CPU Control Outputs
    output wire        SYS_PH2,     // Registered Glitch-Free CPU Clock
    output wire        RESB,        // Active-Low CPU Reset
    output wire        NMIB,        // NMI Interrupt (Active Low)
    output wire        CPU_BE,      // CPU Bus Enable

    // Memory Control Outputs
    output wire        OEB,         // Output Enable (Active Low)
    output wire        WEB,         // Write Enable (Active Low)
    output wire        ROM_CS,      // Flash Chip Select (Active Low)
    output wire        RAM_CS0,     // SRAM Chip 0 Select (Active Low)
    output wire        RAM_CS1,     // SRAM Chip 1 Select (Active Low)
    output wire        RAM_CS2_N,   // SRAM Chip 2 Select (Active Low)
    output wire        RAM_CS3_N,   // SRAM Chip 3 Select (Active Low)

    // Peripheral Chip Selects
    output wire        VIA_CS_N,    // Primary VIA Select (Active Low)
    output wire        T_CS_N,      // Teensy 4.1 FPU Select (Active Low)
    output wire        COPROC_CS_N, // Pico 2 W Co-Processor Select (Active Low)
    output wire        UART_CS,     // Dual UART Select (Active Low)

    // Bank Address Outputs (BA0-BA2 also drive Flash/SRAM A16-A18; tri-stated in PROG)
    output wire        BA0,
    output wire        BA1,
    output wire        BA2,
    output wire        BA3,
    output wire        BA4,
    output wire        BA5,
    output wire        BA6,
    output wire        BA7,

    // Keyboard Interface (CH9350) & Interrupt
    input  wire        KBD_RX,      // UART RX from CH9350 TX (PIN_81)
    output wire        IRQ4B_N,     // Active-low IRQ (shared KBD + SPI)

    // Debug LED (Active High -> NPN Q4 SS8050 on PIN_14)
    output wire        Debug_LED,

    // Shared SPI Interface (SD Card + SPI RTC)
    input  wire        SD_MISO,     // Shared SPI MISO (PIN_97)
    output wire        SD_CS_N,     // SD Card chip select, active low (PIN_92)
    output wire        RTC_CS_N,    // SPI RTC chip select, active low (PIN_72)
    output wire        SD_CLK,      // Shared SPI clock (PIN_95)
    output wire        SD_MOSI      // Shared SPI MOSI (PIN_98)
);

// ============================================================================
// 1. INTERNAL SIGNALS & REGISTERS
// ============================================================================

reg [1:0]  rst_sync         = 2'b11;
reg [1:0]  step_sync        = 2'b00;
reg [1:0]  mode_sync        = 2'b00;
reg [1:0]  bus_req_sync_reg = 2'b00;
reg        step_d           = 1'b0;
reg        mode_d           = 1'b0;

// Single-step sequencer
localparam [1:0] STEP_IDLE    = 2'd0;
localparam [1:0] STEP_ARMED   = 2'd1;
localparam [1:0] STEP_IN_HIGH = 2'd2;

reg [1:0]  step_state;
reg        step_req;
wire       step_mode;
wire       step_ph2_allow;

// Registered CPU Clock & Wait-State Generator
reg        sys_ph2_reg;
reg [2:0]  ph2_cnt;
reg        rom_wait_done;

// 1 Hz Slow Clock Generator & Handover FSM
reg [23:0] slow_counter;
reg        slow_clk_reg;
reg        clk_sel_reg;
localparam [1:0] HO_IDLE     = 2'd0;
localparam [1:0] HO_WAIT_LOW = 2'd1;
reg [1:0]  handover_state;

// Transparent High-Address Latch (A16-A23, WDC 74x573 equivalent)
reg [7:0]  addr_high_latch;

// Linear NEO Configuration Registers ($00A000-$00A07F)
reg        ram_en_e000;   // Config Reg 1 D[0]
reg        mon_wp;        // Config Reg 1 D[1]

reg        flash_wr_en;   // Config Reg 2 D[0]
reg        step_en;       // Config Reg 2 D[1]
reg        brk_trap_en;   // Config Reg 2 D[2]
reg        slow_mode_en;  // Config Reg 2 D[3]

// BRK Trap & NMI Single-Step State
reg        brk_halt_reg;
reg        nmi_req_d;
reg        nmi_pulse;

// Bus Arbitration FSM State
localparam [2:0] PROG_NORMAL   = 3'd0;
localparam [2:0] PROG_SAFE     = 3'd1;
localparam [2:0] PROG_TRI      = 3'd2;
localparam [2:0] PROG_ACK      = 3'd3;
localparam [2:0] PROG_RELEASE  = 3'd4;
localparam [2:0] PROG_RST_HOLD = 3'd5;

localparam [5:0] PROG_RST_HOLD_TICKS = 6'd63;

reg [2:0]  prog_state = PROG_RST_HOLD;
reg [5:0]  prog_delay = PROG_RST_HOLD_TICKS;

wire       sync_int;
wire       in_reset;
wire       legacy_mode;
wire       native_mode;
wire       mode_eff;
wire       bank_00;
wire       io_region;
wire       sw_strobe;

wire       prog_active;
wire       prog_flash_inactive;
wire       prog_flash_highz;
wire       bus_requested;

// Bidirectional data bus read snapshot
wire [7:0] D_bus = D;

// Keyboard UART Receiver (115200 baud @ 16 MHz OSCIN)
localparam [2:0] KBD_IDLE       = 3'd0;
localparam [2:0] KBD_START      = 3'd1;
localparam [2:0] KBD_DATA       = 3'd2;
localparam [2:0] KBD_STOP       = 3'd3;
localparam [7:0] KBD_HALF_TICKS = 8'd69;
localparam [7:0] KBD_FULL_TICKS = 8'd138;

reg [1:0]  kbd_rx_sync;
reg [2:0]  kbd_rx_state;
reg [7:0]  kbd_shift_reg;
reg [2:0]  kbd_bit_cnt;
reg [7:0]  kbd_baud_ctr;
reg [7:0]  kbd_data_reg;
reg        kbd_irq_flag;

wire       kbd_data_oe;
wire [7:0] kbd_data_out;

// SPI Controller wires
wire       sd_sel;
wire       sd_stream_sel;
wire       sd_read_strobe;
wire       sd_write_strobe;
wire       sd_irq_flag;
wire       sd_need_wait;
wire [7:0] sd_data_out;
wire       sd_data_oe;

// Forward wire for Flash wait-state request
wire       rom_selected;

// ============================================================================
// 2. INPUT SYNCHRONIZATION & CONTROL MODES
// ============================================================================

always @(posedge OSCIN) begin
    rst_sync         <= {rst_sync[0],         ~RST_REQ_N};
    step_sync        <= {step_sync[0],        STEP_BTN};
    mode_sync        <= {mode_sync[0],        MODE_SEL};
    bus_req_sync_reg <= {bus_req_sync_reg[0], ~BUS_REQ_N};

    step_d <= step_sync[1];
    mode_d <= mode_sync[1];
end

wire rst_btn      = rst_sync[1];
wire step_btn     = step_sync[1];
wire mode_sw      = mode_sync[1];
assign bus_requested = bus_req_sync_reg[1];

wire step_rise    = step_btn & ~step_d;
wire mode_sw_edge = mode_sw ^ mode_d;

assign in_reset    = rst_btn | (prog_state != PROG_NORMAL);
assign native_mode = ~E_FLAG & ~in_reset;
assign legacy_mode = ~native_mode;
assign mode_eff    = mode_sw;
assign sync_int    = VPA & VDA;
assign step_mode   = mode_sw;

// ============================================================================
// 3. REGISTERED GLITCH-FREE SYS_PH2 GENERATOR (8 / 4 / 2 / 1 MHz & 1 Hz)
// ============================================================================

wire [2:0] half_limit =
    ({CKSEL1, CKSEL0} == 2'b00) ? 3'd0 : // 8 MHz (16 MHz / 2)
    ({CKSEL1, CKSEL0} == 2'b01) ? 3'd1 : // 4 MHz (16 MHz / 4)
    ({CKSEL1, CKSEL0} == 2'b10) ? 3'd3 : // 2 MHz (16 MHz / 8)
                                  3'd7;  // 1 MHz (16 MHz / 16)

wire is_8mhz         = ({CKSEL1, CKSEL0} == 2'b00) & ~clk_sel_reg;
wire handover_active = (handover_state != HO_IDLE);
wire cpu_halt        = prog_active | brk_halt_reg | ~step_ph2_allow | handover_active;

// True falling edge of SYS_PH2 in OSCIN domain (valid across all speeds)
wire ph2_falling_tick = sys_ph2_reg & ~in_reset &
                        (clk_sel_reg ? ~slow_clk_reg : (ph2_cnt >= half_limit));

// Single-cycle commit strobe for all CPU-domain registers (honors RDY wait states)
wire cpu_cycle_end    = ph2_falling_tick & RDY;

wire rom_wait_req     = is_8mhz & rom_selected & (VPA | VDA) & ~rom_wait_done;
wire sd_wait_req      = sd_stream_sel & sd_need_wait;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        sys_ph2_reg   <= 1'b0;
        ph2_cnt       <= 3'd0;
        rom_wait_done <= 1'b0;
    end else if (sys_ph2_reg) begin
        // Never chop an active high pulse short (zero runt pulses)
        if (clk_sel_reg) begin
            if (!slow_clk_reg) begin
                sys_ph2_reg <= 1'b0;
                ph2_cnt     <= 3'd0;
            end
        end else begin
            if (ph2_cnt >= half_limit) begin
                sys_ph2_reg <= 1'b0;
                ph2_cnt     <= 3'd0;
            end else begin
                ph2_cnt     <= ph2_cnt + 3'd1;
            end
        end
    end else begin
        // SYS_PH2 currently LOW: gate rising edge on halts and auto-waits
        if (cpu_halt) begin
            ph2_cnt <= 3'd0;
        end else if (clk_sel_reg) begin
            if (slow_clk_reg && !sd_wait_req) begin
                sys_ph2_reg   <= 1'b1;
                ph2_cnt       <= 3'd0;
                rom_wait_done <= 1'b0;
            end
        end else begin
            if (ph2_cnt >= half_limit) begin
                if (sd_wait_req) begin
                    // Hold SYS_PH2 low until SPI stream register is ready
                    sys_ph2_reg <= 1'b0;
                end else if (rom_wait_req) begin
                    // Insert 1 OSCIN tick (+62.5 ns) low wait for 70 ns Flash @ 8 MHz
                    sys_ph2_reg   <= 1'b0;
                    rom_wait_done <= 1'b1;
                end else begin
                    sys_ph2_reg   <= 1'b1;
                    ph2_cnt       <= 3'd0;
                    rom_wait_done <= 1'b0;
                end
            end else begin
                ph2_cnt <= ph2_cnt + 3'd1;
            end
        end
    end
end

// Single-step sequencer (releases exactly one full SYS_PH2 pulse per button press)
always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        step_state <= STEP_IDLE;
        step_req   <= 1'b0;
    end else if (!step_mode || mode_sw_edge) begin
        step_state <= STEP_IDLE;
        step_req   <= 1'b0;
    end else begin
        if (step_rise && !brk_halt_reg && (step_state == STEP_IDLE) && !step_req) begin
            step_req <= 1'b1;
        end

        case (step_state)
            STEP_IDLE: begin
                if (step_req && !sys_ph2_reg) begin
                    step_req   <= 1'b0;
                    step_state <= STEP_ARMED;
                end
            end
            STEP_ARMED: begin
                if (ph2_falling_tick) begin
                    step_state <= STEP_IDLE;
                end else if (sys_ph2_reg) begin
                    step_state <= STEP_IN_HIGH;
                end
            end
            STEP_IN_HIGH: begin
                if (ph2_falling_tick) begin
                    step_state <= STEP_IDLE;
                end
            end
            default: begin
                step_state <= STEP_IDLE;
            end
        endcase
    end
end

assign step_ph2_allow = (!step_mode) || (step_state != STEP_IDLE);

// 1 Hz Slow Clock Generator & Glitch-Free Handover FSM
always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        slow_counter <= 24'd0;
        slow_clk_reg <= 1'b0;
    end else begin
        if (slow_counter >= SLOW_HALF_TICKS) begin
            slow_counter <= 24'd0;
            slow_clk_reg <= ~slow_clk_reg;
        end else begin
            slow_counter <= slow_counter + 24'd1;
        end
    end
end

wire is_user_space  = ~A15 | (~A14 & ~A13);
wire target_is_slow = slow_mode_en & is_user_space & legacy_mode;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        handover_state <= HO_IDLE;
        clk_sel_reg    <= 1'b0;
    end else begin
        case (handover_state)
            HO_IDLE: begin
                if (target_is_slow != clk_sel_reg) begin
                    handover_state <= HO_WAIT_LOW;
                end
            end
            HO_WAIT_LOW: begin
                if (!sys_ph2_reg && (!target_is_slow || !slow_clk_reg)) begin
                    clk_sel_reg    <= target_is_slow;
                    handover_state <= HO_IDLE;
                end
            end
            default: begin
                handover_state <= HO_IDLE;
            end
        endcase
    end
end

// ============================================================================
// 4. TRANSPARENT HIGH-ADDRESS LATCH (BA0-BA7, WDC 74x573 TIMING)
// ============================================================================
// Open while SYS_PH2 is LOW so BA0-BA7 and memory CS settle BEFORE PHI2 rises.
// Closed while SYS_PH2 is HIGH or RDY is LOW so bank address never corrupts.

wire cpu_running   = ~(in_reset | brk_halt_reg | ~step_ph2_allow);
wire bank_latch_en = ~sys_ph2_reg & RDY & cpu_running & ~prog_active;

always @(*) begin
    if (in_reset) begin
        addr_high_latch = 8'h00;
    end else if (bank_latch_en) begin
        addr_high_latch = D_bus;
    end
end

// Effective bank byte: forced to $00 in Emulation Mode
wire [7:0] full_addr_hi = legacy_mode ? 8'h00 : addr_high_latch;

// Bank $00 decode (Bank $00 in Native Mode, or always in Emulation Mode)
assign bank_00   = (full_addr_hi == 8'h00);
assign io_region = bank_00 & A15 & ~A14 & A13 & ~A12; // $00A000-$00AFFF ONLY
assign sw_strobe = ~sync_int & ~RWB & bank_00 & ~prog_active;

// ============================================================================
// 5. BUS ARBITRATION FSM (TEENSY 4.1 FLASH PROGRAMMER HANDSHAKE)
// ============================================================================

always @(posedge OSCIN) begin
    if (rst_btn) begin
        prog_state <= PROG_RST_HOLD;
        prog_delay <= PROG_RST_HOLD_TICKS;
    end else begin
        case (prog_state)
            PROG_RST_HOLD: begin
                if (bus_requested) begin
                    prog_delay <= PROG_RST_HOLD_TICKS;
                end else if (prog_delay != 6'd0) begin
                    prog_delay <= prog_delay - 6'd1;
                end else begin
                    prog_state <= PROG_NORMAL;
                end
            end
            PROG_NORMAL: begin
                if (bus_requested) begin
                    prog_state <= PROG_SAFE;
                    prog_delay <= 6'd16;
                end
            end
            PROG_SAFE: begin
                if (prog_delay != 6'd0) begin
                    prog_delay <= prog_delay - 6'd1;
                end else begin
                    prog_state <= PROG_TRI;
                    prog_delay <= 6'd16;
                end
            end
            PROG_TRI: begin
                if (prog_delay != 6'd0) begin
                    prog_delay <= prog_delay - 6'd1;
                end else begin
                    prog_state <= PROG_ACK;
                end
            end
            PROG_ACK: begin
                if (!bus_requested) begin
                    prog_state <= PROG_RELEASE;
                    prog_delay <= 6'd32;
                end
            end
            PROG_RELEASE: begin
                if (prog_delay != 6'd0) begin
                    prog_delay <= prog_delay - 6'd1;
                end else begin
                    prog_state <= PROG_NORMAL;
                end
            end
            default: begin
                prog_state <= PROG_RST_HOLD;
                prog_delay <= PROG_RST_HOLD_TICKS;
            end
        endcase
    end
end

assign prog_active         = (prog_state != PROG_NORMAL);
assign prog_flash_inactive = (prog_state == PROG_SAFE);
assign prog_flash_highz    = (prog_state == PROG_TRI)     ||
                             (prog_state == PROG_ACK)     ||
                             (prog_state == PROG_RELEASE) ||
                             (prog_state == PROG_RST_HOLD);

assign BUS_ACK_N = (prog_state == PROG_ACK) ? 1'b0 : 1'b1;
assign CPU_BE    = prog_active ? 1'b0 : 1'b1;

// ============================================================================
// 6. CONFIGURATION REGISTERS & BANK $00 PERIPHERAL DECODING
// ============================================================================

wire page_a0xx    = io_region & ~A11 & ~A10 & ~A9 & ~A8; // $00A000-$00A0FF

wire blk_cfg1     = page_a0xx & ~A7 & ~A6; // $00A000-$00A03F
wire blk_cfg2     = page_a0xx & ~A7 &  A6; // $00A040-$00A07F
wire blk_cfg      = blk_cfg1 | blk_cfg2;
wire cfg_sw_write = sw_strobe & blk_cfg;

wire blk_kbd      = page_a0xx &  A7 & ~A6; // $00A080-$00A0BF
wire blk_hi       = page_a0xx &  A7 &  A6; // $00A0C0-$00A0FF
wire cs1_sel      = blk_hi    &  A5 & ~A4; // $00A0E0-$00A0EF

// Shared SPI Controller Window: $00A0E0-$00A0E7 (A3=0)
assign sd_sel          = cs1_sel & ~A3;
assign sd_stream_sel   = sd_sel  &  A2 & ~A1 & ~sync_int;
assign sd_read_strobe  = ~sync_int &  RWB & sd_sel & ~prog_active;
assign sd_write_strobe = ~sync_int & ~RWB & sd_sel & ~prog_active;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        ram_en_e000  <= 1'b0;
        mon_wp       <= 1'b0;
        flash_wr_en  <= 1'b0;
        step_en      <= 1'b0;
        brk_trap_en  <= 1'b0;
        slow_mode_en <= 1'b0;
    end else if (cpu_cycle_end && sw_strobe) begin
        if (blk_cfg1) begin
            ram_en_e000 <= D_bus[0];
            mon_wp      <= D_bus[1];
        end
        if (blk_cfg2) begin
            flash_wr_en  <= D_bus[0];
            step_en      <= D_bus[1];
            brk_trap_en  <= D_bus[2];
            slow_mode_en <= D_bus[3];
        end
    end
end

// ============================================================================
// 7. KEYBOARD UART RECEIVER (CH9350 @ 115200 BAUD, SINGLE OSCIN DOMAIN)
// ============================================================================

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        kbd_rx_sync <= 2'b11;
    end else begin
        kbd_rx_sync <= {kbd_rx_sync[0], KBD_RX};
    end
end

wire       kbd_rx          = kbd_rx_sync[1];
wire       kbd_start_det   = (kbd_rx_state == KBD_IDLE) && (!kbd_rx);
wire [7:0] kbd_tick_limit  = (kbd_rx_state == KBD_START) ? KBD_HALF_TICKS : KBD_FULL_TICKS;
wire       kbd_tick        = (kbd_baud_ctr == kbd_tick_limit);
wire       kbd_read_active = ~sync_int & RWB & blk_kbd & ~prog_active;

assign kbd_data_oe  = kbd_read_active & sys_ph2_reg & ~prog_active;
assign kbd_data_out = kbd_irq_flag ? kbd_data_reg : 8'hFF;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        kbd_baud_ctr  <= 8'd0;
        kbd_rx_state  <= KBD_IDLE;
        kbd_bit_cnt   <= 3'd0;
        kbd_shift_reg <= 8'h00;
        kbd_data_reg  <= 8'h00;
        kbd_irq_flag  <= 1'b0;
    end else begin
        // Clear IRQ when CPU finishes reading $00A080-$00A0BF
        if (cpu_cycle_end && kbd_read_active) begin
            kbd_irq_flag <= 1'b0;
        end

        // Baud tick generator
        if (kbd_rx_state == KBD_IDLE || kbd_tick) begin
            kbd_baud_ctr <= 8'd0;
        end else begin
            kbd_baud_ctr <= kbd_baud_ctr + 8'd1;
        end

        // UART RX FSM
        case (kbd_rx_state)
            KBD_IDLE: begin
                if (kbd_start_det) begin
                    kbd_rx_state <= KBD_START;
                    kbd_bit_cnt  <= 3'd0;
                end
            end
            KBD_START: begin
                if (kbd_tick) begin
                    if (!kbd_rx) begin
                        kbd_rx_state  <= KBD_DATA;
                        kbd_bit_cnt   <= 3'd0;
                        kbd_shift_reg <= 8'h00;
                    end else begin
                        kbd_rx_state <= KBD_IDLE;
                    end
                end
            end
            KBD_DATA: begin
                if (kbd_tick) begin
                    kbd_shift_reg <= {kbd_rx, kbd_shift_reg[7:1]};
                    if (kbd_bit_cnt == 3'd7) begin
                        kbd_rx_state <= KBD_STOP;
                        kbd_bit_cnt  <= 3'd0;
                    end else begin
                        kbd_bit_cnt  <= kbd_bit_cnt + 3'd1;
                    end
                end
            end
            KBD_STOP: begin
                if (kbd_tick) begin
                    if (kbd_rx) begin
                        kbd_data_reg <= kbd_shift_reg;
                        kbd_irq_flag <= 1'b1;
                    end
                    kbd_rx_state <= KBD_IDLE;
                end
            end
            default: begin
                kbd_rx_state <= KBD_IDLE;
            end
        endcase
    end
end

assign IRQ4B_N = ((kbd_irq_flag | sd_irq_flag) && !prog_active) ? 1'b0 : 1'b1;

// ============================================================================
// 8. LINEAR 2.5 MB MEMORY MAPPING & CHIP SELECT LOGIC
// ============================================================================

// 2 MB Linear SRAM: $000000-$1FFFFF (Banks $00-$1F)
wire sram_bank_valid    = (full_addr_hi[7:5] == 3'b000);

// 512 KB Linear Flash: $200000-$27FFFF (Banks $20-$27)
wire flash_linear_space = (full_addr_hi[7:3] == 5'b00100);

// Bank $00 Cold-Boot Monitor Overlay: $00E000-$00FFFF
wire boot_mon_space     = bank_00 & A15 & A14 & A13;

// Flash Chip Select (reads $00E000-$00FFFF while ram_en_e000=0, or $200000-$27FFFF)
assign rom_selected     = (boot_mon_space & ~ram_en_e000 & RWB) |
                          (flash_linear_space & (RWB | flash_wr_en));
wire   normal_rom_cs    = ~rom_selected;

// Bank $00 Peripheral Chip Selects (io_region is already gated by bank_00)
wire via_base           = io_region & A11 & ~A10 & ~A9 & ~A8; // $00A800-$00A8FF
wire normal_via_cs_n    = ~(via_base & ~A7 & ~A6);            // $00A800-$00A83F
wire normal_t_cs_n      = ~(via_base & ~A7 &  A6);            // $00A840-$00A87F
wire normal_coproc_cs_n = ~(via_base &  A7 & ~A6);            // $00A880-$00A8BF

wire uart_sel           = io_region & A11 & ~A10 & ~A9 &  A8; // $00A900-$00A9FF
wire normal_uart_cs     = ~uart_sel;

wire periph_selected    = ~normal_via_cs_n | ~normal_t_cs_n | ~normal_coproc_cs_n |
                          uart_sel | blk_kbd | sd_sel;

// SRAM Selection ($000000-$1FFFFF except Flash read or Bank $00 peripheral)
wire ram_selected       = sram_bank_valid & ~rom_selected & ~periph_selected;
wire [1:0] ram_chip_idx = full_addr_hi[4:3];

wire normal_ram_cs0     = ~(ram_selected & (ram_chip_idx == 2'd0));
wire normal_ram_cs1     = ~(ram_selected & (ram_chip_idx == 2'd1));
wire normal_ram_cs2     = ~(ram_selected & (ram_chip_idx == 2'd2));
wire normal_ram_cs3     = ~(ram_selected & (ram_chip_idx == 2'd3));

// ============================================================================
// 9. STROBES, NMI SINGLE-STEP & BRK TRAP (SINGLE OSCIN DOMAIN)
// ============================================================================

wire mem_bus_hold   = mode_eff & legacy_mode & ~uart_sel;
wire normal_oeb     = ~(RWB & (sys_ph2_reg | mem_bus_hold));

wire mon_wp_inhibit = boot_mon_space & mon_wp;
wire normal_web     = ~(sys_ph2_reg & ~RWB & ~cfg_sw_write & ~mon_wp_inhibit);

// NMI single-step ($0000-$9FFF)
wire nmi_user_addr  = ~A15 | (~A14 & ~A13);
wire nmi_req        = step_en & sync_int & nmi_user_addr &
                      step_ph2_allow & ~in_reset & ~prog_active & ~brk_halt_reg;

wire brk_op         = (D_bus == 8'h00);

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        nmi_req_d    <= 1'b0;
        nmi_pulse    <= 1'b0;
        brk_halt_reg <= 1'b0;
    end else begin
        // Release BRK halt immediately on STEP_BTN rising edge
        if (brk_halt_reg && step_rise) begin
            brk_halt_reg <= 1'b0;
        end

        if (cpu_cycle_end) begin
            nmi_req_d <= nmi_req;
            if (nmi_req && !nmi_req_d) begin
                nmi_pulse <= 1'b1;
            end else if (nmi_pulse) begin
                nmi_pulse <= 1'b0;
            end

            if (brk_trap_en && cpu_running && sync_int && brk_op && !flash_wr_en) begin
                brk_halt_reg <= 1'b1;
            end
        end
    end
end

// ============================================================================
// 10. OUTPUT MULTIPLEXERS & DATA BUS DRIVER
// ============================================================================

assign SYS_PH2     = sys_ph2_reg;
assign RESB        = ~in_reset;
assign NMIB        = (prog_active || in_reset || brk_halt_reg) ? 1'b1 : ~nmi_pulse;

assign RAM_CS0     = prog_active ? 1'b1 : normal_ram_cs0;
assign RAM_CS1     = prog_active ? 1'b1 : normal_ram_cs1;
assign RAM_CS2_N   = prog_active ? 1'b1 : normal_ram_cs2;
assign RAM_CS3_N   = prog_active ? 1'b1 : normal_ram_cs3;
assign VIA_CS_N    = prog_active ? 1'b1 : normal_via_cs_n;
assign T_CS_N      = prog_active ? 1'b1 : normal_t_cs_n;
assign COPROC_CS_N = prog_active ? 1'b1 : normal_coproc_cs_n;
assign UART_CS     = prog_active ? 1'b1 : normal_uart_cs;

// BA0-BA2 drive Flash/SRAM A16-A18 directly -> tri-state during Teensy Flash programming
assign BA0         = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b0 : full_addr_hi[0];
assign BA1         = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b0 : full_addr_hi[1];
assign BA2         = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b0 : full_addr_hi[2];
assign BA3         = full_addr_hi[3];
assign BA4         = full_addr_hi[4];
assign BA5         = full_addr_hi[5];
assign BA6         = full_addr_hi[6];
assign BA7         = full_addr_hi[7];

assign ROM_CS      = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b1 : normal_rom_cs;
assign OEB         = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b1 : normal_oeb;
assign WEB         = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b1 : normal_web;

// Active-high status LED (drives NPN Q4 SS8050 on PIN_14)
assign Debug_LED   = (sys_ph2_reg && !in_reset && !brk_halt_reg) ? 1'b1 : 1'b0;

assign D = (sd_data_oe | kbd_data_oe) ?
           (sd_data_oe ? sd_data_out : kbd_data_out) :
           8'hzz;

// ============================================================================
// 11. SHARED SPI MASTER INSTANCE ($00A0E0-$00A0E7: SD CARD + SPI RTC)
// ============================================================================

sd_spi_controller u_sd_card (
    .oscin         (OSCIN),
    .sys_ph2       (sys_ph2_reg),
    .cpu_cycle_end (cpu_cycle_end),
    .in_reset      (in_reset),
    .prog_active   (prog_active),

    .sd_sel        (sd_sel),
    .sd_read       (sd_read_strobe),
    .sd_write      (sd_write_strobe),
    .rwb           (RWB),

    .A2            (A2),
    .A1            (A1),
    .A0            (A0),

    .D_in          (D_bus),
    .D_out         (sd_data_out),
    .D_oe          (sd_data_oe),

    .sd_need_wait  (sd_need_wait),
    .sd_irq        (sd_irq_flag),

    .SD_CS_N       (SD_CS_N),
    .RTC_CS_N      (RTC_CS_N),
    .SD_CLK        (SD_CLK),
    .SD_MOSI       (SD_MOSI),
    .SD_MISO       (SD_MISO)
);

endmodule


// ============================================================================
// SHARED SPI MASTER MODULE ($00A0E0-$00A0E7)
// 2-Byte Double Buffer + 16 MHz OSCIN SPI Engine (Mode 0 / Mode 1) + Multi-CS
// ============================================================================
module sd_spi_controller (
    input  wire        oscin,
    input  wire        sys_ph2,
    input  wire        cpu_cycle_end,
    input  wire        in_reset,
    input  wire        prog_active,

    input  wire        sd_sel,
    input  wire        sd_read,
    input  wire        sd_write,
    input  wire        rwb,

    input  wire        A2,
    input  wire        A1,
    input  wire        A0,

    input  wire [7:0]  D_in,
    output wire [7:0]  D_out,
    output wire        D_oe,

    output wire        sd_need_wait,
    output wire        sd_irq,

    output wire        SD_CS_N,
    output wire        RTC_CS_N,
    output wire        SD_CLK,
    output wire        SD_MOSI,
    input  wire        SD_MISO
);

    localparam [1:0] SPI_IDLE      = 2'd0;
    localparam [1:0] SPI_WAIT_RISE = 2'd1;
    localparam [1:0] SPI_WAIT_FALL = 2'd2;

    reg [7:0]  tx_hold;
    reg [7:0]  rx_hold;
    reg        tx_hold_full;
    reg        rx_hold_full;

    reg        enable_reg;
    reg        cs_reg;
    reg        dev_sel_reg; // 0 = SD_CS_N, 1 = RTC_CS_N
    reg        cpha_reg;    // 0 = Mode 0 (SD / PCF2129), 1 = Mode 1 (DS3234)
    reg        sd_error;
    reg [4:0]  clk_div_reg;

    reg [1:0]  spi_state;
    reg [4:0]  spi_cnt;
    reg        spi_clk_reg;
    reg        mosi_reg;
    reg [2:0]  bit_cnt;
    reg [7:0]  tx_shift;
    reg [7:0]  rx_shift;

    // Register decode inside $00A0E0-$00A0E7
    wire sel_data   = sd_sel & ~A2 & ~A1 & ~A0; // $A0E0
    wire sel_stat   = sd_sel & ~A2 & ~A1 &  A0; // $A0E1
    wire sel_clk    = sd_sel & ~A2 &  A1 & ~A0; // $A0E2
    wire sel_cnt    = sd_sel & ~A2 &  A1 &  A0; // $A0E3
    wire sel_stream = sd_sel &  A2 & ~A1;       // $A0E4 & $A0E5 (16-bit stream)

    wire rd_data    = sd_read  & sel_data;
    wire rd_stat    = sd_read  & sel_stat;
    wire rd_clk     = sd_read  & sel_clk;
    wire rd_cnt     = sd_read  & sel_cnt;
    wire rd_stream  = sd_read  & sel_stream;

    wire wr_data    = sd_write & (sel_data | sel_stream);
    wire wr_stat    = sd_write & sel_stat;
    wire wr_clk     = sd_write & sel_clk;

    wire flush_cmd  = cpu_cycle_end & wr_stat & D_in[4];

    wire sd_busy    = (spi_state != SPI_IDLE);
    wire sd_active  = enable_reg & cs_reg;

    wire tx_empty   = ~tx_hold_full;
    wire tx_full    =  tx_hold_full;
    wire rx_empty   = ~rx_hold_full;

    assign sd_need_wait = sd_active & (rwb ? (~rx_hold_full & (sd_busy | tx_hold_full)) : tx_hold_full);
    assign sd_irq       = rx_hold_full | sd_error;
    assign D_oe         = sd_read & sys_ph2 & ~prog_active;

    wire [7:0] sd_status = {
        sd_irq,       // bit 7
        tx_full,      // bit 6
        rx_empty,     // bit 5
        sd_busy,      // bit 4
        sd_error,     // bit 3
        cs_reg,       // bit 2
        enable_reg,   // bit 1
        tx_empty      // bit 0
    };

    wire [7:0] sd_count     = {3'b000, rx_hold_full, 3'b000, tx_hold_full};
    wire [7:0] rx_byte_done = cpha_reg ? {rx_shift[6:0], SD_MISO} : rx_shift;

    assign D_out =
        (rd_data | rd_stream) ? (rx_empty ? 8'hFF : rx_hold) :
        rd_stat               ? sd_status :
        rd_clk                ? {3'b000, clk_div_reg} :
        rd_cnt                ? sd_count :
        8'hFF;

    assign SD_CS_N  = (sd_active && !dev_sel_reg) ? 1'b0 : 1'b1;
    assign RTC_CS_N = (sd_active &&  dev_sel_reg) ? 1'b0 : 1'b1;
    assign SD_CLK   = sd_active ? spi_clk_reg : 1'b0;
    assign SD_MOSI  = sd_active ? mosi_reg : 1'b1;

    always @(posedge oscin or posedge in_reset) begin
        if (in_reset) begin
            tx_hold      <= 8'hFF;
            rx_hold      <= 8'hFF;
            tx_hold_full <= 1'b0;
            rx_hold_full <= 1'b0;

            enable_reg   <= 1'b0;
            cs_reg       <= 1'b0;
            dev_sel_reg  <= 1'b0;
            cpha_reg     <= 1'b0;
            sd_error     <= 1'b0;
            clk_div_reg  <= 5'd19; // 400 kHz @ 16 MHz OSCIN

            spi_state    <= SPI_IDLE;
            spi_cnt      <= 5'd0;
            spi_clk_reg  <= 1'b0;
            mosi_reg     <= 1'b1;
            bit_cnt      <= 3'd0;
            tx_shift     <= 8'd0;
            rx_shift     <= 8'd0;
        end else begin
            // --- CPU Bus Register Accesses (true falling edge of SYS_PH2) ---
            if (cpu_cycle_end) begin
                if (wr_data) begin
                    if (!tx_hold_full) begin
                        tx_hold      <= D_in;
                        tx_hold_full <= 1'b1;
                    end else begin
                        sd_error <= 1'b1;
                    end
                end else if (rd_stream && rx_hold_full && !tx_hold_full) begin
                    tx_hold      <= 8'hFF;
                    tx_hold_full <= 1'b1;
                end

                if ((rd_data || rd_stream) && rx_hold_full) begin
                    rx_hold_full <= 1'b0;
                end

                if (wr_stat) begin
                    enable_reg  <= D_in[0];
                    cs_reg      <= D_in[1];
                    dev_sel_reg <= D_in[5];
                    cpha_reg    <= D_in[6];

                    if (D_in[2] || D_in[3]) begin
                        sd_error <= 1'b0;
                    end

                    if (D_in[4]) begin
                        tx_hold_full <= 1'b0;
                        rx_hold_full <= 1'b0;
                        sd_error     <= 1'b0;
                    end
                end

                if (wr_clk) begin
                    clk_div_reg <= D_in[4:0];
                end
            end

            // --- SPI Master Engine (Mode 0 & Mode 1, 16 MHz OSCIN domain) ---
            if (!sd_active || flush_cmd) begin
                spi_state   <= SPI_IDLE;
                spi_clk_reg <= 1'b0;
                spi_cnt     <= 5'd0;
            end else begin
                case (spi_state)
                    SPI_IDLE: begin
                        spi_clk_reg <= 1'b0;
                        spi_cnt     <= 5'd0;
                        if (tx_hold_full) begin
                            tx_shift     <= tx_hold;
                            tx_hold_full <= 1'b0;
                            rx_shift     <= 8'd0;
                            bit_cnt      <= 3'd0;
                            if (!cpha_reg) begin
                                mosi_reg <= tx_hold[7];
                            end
                            spi_state <= SPI_WAIT_RISE;
                        end
                    end
                    SPI_WAIT_RISE: begin
                        if (spi_cnt == clk_div_reg) begin
                            spi_cnt     <= 5'd0;
                            spi_clk_reg <= 1'b1;
                            if (cpha_reg) begin
                                // Mode 1: shift MOSI out on rising edge
                                mosi_reg <= tx_shift[7];
                                tx_shift <= {tx_shift[6:0], 1'b0};
                            end else begin
                                // Mode 0: sample MISO on rising edge
                                rx_shift <= {rx_shift[6:0], SD_MISO};
                            end
                            spi_state <= SPI_WAIT_FALL;
                        end else begin
                            spi_cnt <= spi_cnt + 5'd1;
                        end
                    end
                    SPI_WAIT_FALL: begin
                        if (spi_cnt == clk_div_reg) begin
                            spi_cnt     <= 5'd0;
                            spi_clk_reg <= 1'b0;
                            if (bit_cnt == 3'd7) begin
                                if (!rx_hold_full || (cpu_cycle_end && (rd_data || rd_stream))) begin
                                    rx_hold      <= rx_byte_done;
                                    rx_hold_full <= 1'b1;
                                end else begin
                                    sd_error <= 1'b1;
                                end

                                if (tx_hold_full) begin
                                    tx_shift     <= tx_hold;
                                    tx_hold_full <= 1'b0;
                                    rx_shift     <= 8'd0;
                                    bit_cnt      <= 3'd0;
                                    if (!cpha_reg) begin
                                        mosi_reg <= tx_hold[7];
                                    end
                                    spi_state <= SPI_WAIT_RISE;
                                end else begin
                                    spi_state <= SPI_IDLE;
                                end
                            end else begin
                                bit_cnt <= bit_cnt + 3'd1;
                                if (cpha_reg) begin
                                    // Mode 1: sample MISO on falling edge
                                    rx_shift <= {rx_shift[6:0], SD_MISO};
                                end else begin
                                    // Mode 0: shift next MOSI bit on falling edge
                                    mosi_reg <= tx_shift[6];
                                    tx_shift <= {tx_shift[6:0], 1'b0};
                                end
                                spi_state <= SPI_WAIT_RISE;
                            end
                        end else begin
                            spi_cnt <= spi_cnt + 5'd1;
                        end
                    end
                    default: begin
                        spi_state <= SPI_IDLE;
                    end
                endcase
            end
        end
    end

endmodule