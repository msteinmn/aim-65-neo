/*
================================================================================
AIM-65 NEO CPLD CONTROLLER — LINEAR 2.5 MB ARCHITECTURE (Rev D.0)
TARGET DEVICE: Altera MAX II EPM570T100C5 (TQFP-100)
================================================================================
Memory Map:
  - $000000-$1FFFFF (Banks $00-$1F): 2 MB Linear SRAM (4 x 512 KB chips)
  - $200000-$27FFFF (Banks $20-$27): 512 KB Linear Flash (SST39VF040)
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
  - $00A080-$00A0BF : CH9350 Keyboard Buffer (R)
  - $00A0E0-$00A0E7 : SD Card SPI Controller (R/W):
                        $A0E0 = SD_DATA   (R: pop RX, W: push TX)
                        $A0E1 = SD_STAT/CTL
                        $A0E2 = SD_CLK_DIV
                        $A0E3 = SD_FIFO_COUNT
                        $A0E4 = SD_STREAM (R: pop RX & auto-push $FF to TX; W: push TX)
  - $00A800-$00A83F : VIA 1 (U10)
  - $00A840-$00A87F : Teensy 4.1 FPU / Expansion (T_CS_N)
  - $00A900-$00A9FF : Dual UART (XR16M752)
  - $00E000-$00FFFF : Boot Overlay (reads Flash $20E000 while RAM_EN_E000=0,
                      writes pass through to Bank $00 SRAM while MON_WP=0)
================================================================================
*/

module AIM65_control_4D (
    // System Clock & Reset
    input  wire        OSCIN,       // 8 MHz Master Oscillator (Global Clock Pin)
    input  wire        RST_REQ_N,   // Active-low reset request

    // Operator Controls
    input  wire        STEP_BTN,    // Single Step Button, active high, externally debounced
    input  wire        MODE_SEL,    // RUN/PULSE DIP Switch, high = single-step
    input  wire        CKSEL0,      // Clock Divider Select Bit 0
    input  wire        CKSEL1,      // Clock Divider Select Bit 1

    // CPU Bus Status Inputs
    input  wire        VPA,         // Valid Program Address
    input  wire        VDA,         // Valid Data Address
    input  wire        RDY,         // CPU Ready Signal
    input  wire        RWB,         // Read/Write Bar
    input  wire        E_FLAG,      // Emulation Flag (1=Legacy, 0=Native)

    // Data Bus (bidirectional for SD/KBD register reads)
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

    // Bus Arbitration (Teensy Handshake)
    input  wire        BUS_REQ_N,   // Open-Collector Request
    output wire        BUS_ACK_N,   // Grant (Active Low)

    // CPU Control Outputs
    output wire        SYS_PH2,     // Gated CPU Clock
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
    output wire        T_CS_N,      // Teensy Chip Select (Active Low)
    output wire        UART_CS,     // UART Page Select (Active Low)

    // High Address Outputs
    output wire        FLASH_A16,
    output wire        FLASH_A17,
    output wire        FLASH_A18,
    output wire        RAM_A16,
    output wire        RAM_A17,
    output wire        RAM_A18,

    // Exposed Bank Address Lines
    output wire        BA0,
    output wire        BA1,
    output wire        BA2,
    output wire        BA3,
    output wire        BA4,
    output wire        BA5,
    output wire        BA6,
    output wire        BA7,

    // Keyboard Interface (CH9350)
    input  wire        KBD_RX,      // UART RX from CH9350 TX
    output wire        IRQ4B_N,     // Interrupt Request (Active Low), shared KBD + SD

    // Debug LED
    output wire        Debug_LED_N, // Status LED (Active Low), PIN_14

    // SD Card SPI Interface
    input  wire        SD_MISO,     // SD data to CPLD, PIN_97
    output wire        SD_CS_N,     // SD chip select, active low, PIN_92
    output wire        SD_CLK,      // SPI clock to SD card, PIN_95
    output wire        SD_MOSI      // CPLD data to SD card, PIN_98
);

// ============================================================================
// 1. INTERNAL SIGNALS & REGISTERS
// ============================================================================

reg [1:0]  rst_sync;
reg [1:0]  step_sync;
reg [1:0]  mode_sync;
reg [1:0]  bus_req_sync_reg;
reg        step_d;
reg        mode_d;

// Single-step sequencer
localparam STEP_IDLE      = 2'd0;
localparam STEP_WAIT_RISE = 2'd1;
localparam STEP_PASS_HIGH = 2'd2;

reg [1:0] step_state;
reg       step_req;
wire      step_mode;
wire      step_ph2_allow;

// Internal High-Address Latch (A16-A23)
reg [7:0]  addr_high_latch;

// Linear NEO Configuration Registers ($00A000-$00A07F)
reg        ram_en_e000;   // Config Reg 1 D[0]
reg        mon_wp;        // Config Reg 1 D[1]

reg        flash_wr_en;   // Config Reg 2 D[0]
reg        step_en;       // Config Reg 2 D[1]
reg        brk_trap_en;   // Config Reg 2 D[2]
reg        slow_mode_en;  // Config Reg 2 D[3]

// BRK Trap State
reg        brk_halt_reg;

// Bus Arbitration FSM State
localparam PROG_NORMAL       = 3'd0;
localparam PROG_SAFE         = 3'd1;
localparam PROG_TRI          = 3'd2;
localparam PROG_ACK          = 3'd3;
localparam PROG_RELEASE      = 3'd4;
localparam PROG_RST_HOLD     = 3'd5;

localparam [5:0] PROG_RST_HOLD_TICKS = 6'd63;

reg [2:0]  prog_state = PROG_NORMAL;
reg [5:0]  prog_delay = 6'd0;

// Clock Generation
reg [2:0]  clk_div;
reg        sys_clk_raw;

wire       sys_clk;
wire       sync_int;
wire       in_reset;
wire       legacy_mode;
wire       native_mode;
wire       mode_eff;
wire       bank_00;
wire       io_region;
wire       sw_strobe;

// Handshake Wires
wire prog_active;
wire prog_flash_inactive;
wire prog_flash_highz;
wire bus_requested;

// Bidirectional data bus read snapshot
wire [7:0] D_bus = D;

// Keyboard UART Receiver Logic
reg [2:0]  kbd_rx_state;
reg [7:0]  kbd_shift_reg;
reg [4:0]  kbd_bit_cnt;
reg [15:0] kbd_baud_ctr;
reg [7:0]  kbd_data_reg;
reg        kbd_irq_flag;
wire       kbd_start_det;

// SD Card Controller wires
wire        sd_sel;
wire        sd_read_strobe;
wire        sd_write_strobe;
wire        sd_irq_flag;
wire        sd_need_wait;
wire [7:0]  sd_data_out;
wire        sd_data_oe;
reg         sd_wait_hold;

// Keyboard data bus output wires
wire        kbd_data_oe;
wire [7:0]  kbd_data_out;

// UART States (115200 baud @ 8 MHz OSCIN)
localparam KBD_IDLE       = 3'd0;
localparam KBD_START      = 3'd1;
localparam KBD_DATA       = 3'd2;
localparam KBD_STOP       = 3'd3;
localparam KBD_HALF_TICKS = 16'd34;
localparam KBD_FULL_TICKS = 16'd69;

// 1 Hz Slow Clock Generator & Handover FSM
reg [23:0] slow_counter;
reg        slow_clk_reg;
reg        clk_sel_reg;
localparam HO_IDLE       = 2'd0;
localparam HO_WAIT_OLD_L = 2'd1;
localparam HO_FORCE_LOW  = 2'd2;
reg [1:0]  handover_state;

// NMI single-step one-shot
reg nmi_req_d;
reg nmi_pulse;

// ============================================================================
// 2. CLOCK GENERATION & SYNCHRONIZATION
// ============================================================================

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        clk_div     <= 3'b000;
        sys_clk_raw <= 1'b0;
    end else begin
        case ({CKSEL1, CKSEL0})
            2'b00: begin
                // 4 MHz (8 MHz / 2)
                sys_clk_raw <= ~sys_clk_raw;
            end
            2'b01: begin
                // 2 MHz (8 MHz / 4)
                if (clk_div == 3'b000) begin
                    sys_clk_raw <= ~sys_clk_raw;
                    clk_div     <= 3'b001;
                end else begin
                    clk_div <= 3'b000;
                end
            end
            2'b10: begin
                // 1 MHz (8 MHz / 8)
                if (clk_div == 3'b011) begin
                    sys_clk_raw <= ~sys_clk_raw;
                    clk_div     <= 3'b000;
                end else begin
                    clk_div <= clk_div + 1'b1;
                end
            end
            2'b11: begin
                // 0.5 MHz (8 MHz / 16)
                if (clk_div == 3'b111) begin
                    sys_clk_raw <= ~sys_clk_raw;
                    clk_div     <= 3'b000;
                end else begin
                    clk_div <= clk_div + 1'b1;
                end
            end
            default: begin
                sys_clk_raw <= ~sys_clk_raw;
            end
        endcase
    end
end

assign sys_clk = prog_active ? 1'b0 : sys_clk_raw;

always @(posedge OSCIN) begin
    rst_sync         <= {rst_sync[0],         ~RST_REQ_N};
    step_sync        <= {step_sync[0],        STEP_BTN};
    mode_sync        <= {mode_sync[0],        MODE_SEL};
    bus_req_sync_reg <= {bus_req_sync_reg[0], ~BUS_REQ_N};

    step_d <= step_sync[1];
    mode_d <= mode_sync[1];
end

wire rst_btn  = rst_sync[1];
wire step_btn = step_sync[1];
wire mode_sw  = mode_sync[1];

assign bus_requested = bus_req_sync_reg[1];

wire step_rise    = step_btn & ~step_d;
wire mode_sw_edge = mode_sw ^ mode_d;

assign in_reset    = rst_btn | (prog_state != PROG_NORMAL);
assign native_mode = ~E_FLAG & ~in_reset;
assign legacy_mode = ~native_mode;
assign mode_eff    = mode_sw;
assign sync_int    = VPA & VDA;

// Single-step sequencer
assign step_mode = mode_sw;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        step_state <= STEP_IDLE;
        step_req   <= 1'b0;
    end else if (!step_mode || mode_sw_edge) begin
        step_state <= STEP_IDLE;
        step_req   <= 1'b0;
    end else begin
        if (step_rise && (step_state == STEP_IDLE) && !step_req) begin
            step_req <= 1'b1;
        end

        case (step_state)
            STEP_IDLE: begin
                if (step_req && !sys_clk_raw) begin
                    step_req   <= 1'b0;
                    step_state <= STEP_WAIT_RISE;
                end
            end
            STEP_WAIT_RISE: begin
                if (sys_clk_raw) begin
                    step_state <= STEP_PASS_HIGH;
                end
            end
            STEP_PASS_HIGH: begin
                if (!sys_clk_raw) begin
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

// ============================================================================
// 3. INTERNAL HIGH-ADDRESS LATCHING
// ============================================================================

wire cpu_running = ~(in_reset || brk_halt_reg || !step_ph2_allow);

always @(posedge sys_clk_raw or posedge in_reset) begin
    if (in_reset) begin
        addr_high_latch <= 8'h00;
    end else begin
        if (RDY && cpu_running && !sd_data_oe && !kbd_data_oe) begin
            addr_high_latch <= D_bus;
        end
    end
end

// Effective high bank byte: forced to $00 in Emulation Mode
wire [7:0] full_addr_hi = legacy_mode ? 8'h00 : addr_high_latch;

assign BA0 = full_addr_hi[0];
assign BA1 = full_addr_hi[1];
assign BA2 = full_addr_hi[2];
assign BA3 = full_addr_hi[3];
assign BA4 = full_addr_hi[4];
assign BA5 = full_addr_hi[5];
assign BA6 = full_addr_hi[6];
assign BA7 = full_addr_hi[7];

// Bank $00 decode (Bank $00 in Native Mode, or always in Emulation Mode)
assign bank_00   = (full_addr_hi == 8'h00);
assign io_region = bank_00 & A15 & ~A14 &  A13 & ~A12; // $00A000-$00AFFF ONLY

// Config writes allowed in both Emulation and Native mode (Bank $00 only)
assign sw_strobe = ~sync_int & ~RWB & bank_00 & ~prog_active;

// ============================================================================
// 4. BUS ARBITRATION FSM (TEENSY HANDSHAKE)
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
                prog_delay <= prog_delay - 1'b1;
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
                prog_delay <= prog_delay - 1'b1;
            end else begin
                prog_state <= PROG_TRI;
                prog_delay <= 6'd16;
            end
        end
        PROG_TRI: begin
            if (prog_delay != 6'd0) begin
                prog_delay <= prog_delay - 1'b1;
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
                prog_delay <= prog_delay - 1'b1;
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
// 5. CONFIGURATION REGISTERS & BANK $00 PERIPHERAL DECODING
// ============================================================================

wire page_a0xx = io_region & ~A11 & ~A10 & ~A9 & ~A8; // $00A000-$00A0FF

wire blk_cfg1  = page_a0xx & ~A7 & ~A6; // $00A000-$00A03F
wire blk_cfg2  = page_a0xx & ~A7 &  A6; // $00A040-$00A07F
wire blk_cfg   = blk_cfg1 | blk_cfg2;

// Inhibit SRAM WEB during config register writes to $00A000-$00A07F
wire cfg_sw_write = sw_strobe & blk_cfg;

wire blk_kbd   = page_a0xx &  A7 & ~A6; // $00A080-$00A0BF
wire blk_hi    = page_a0xx &  A7 &  A6; // $00A0C0-$00A0FF
wire cs1_sel   = blk_hi    &  A5 & ~A4; // $00A0E0-$00A0EF

// SD Card Register Window: $00A0E0-$00A0E7 (A3=0)
assign sd_sel = cs1_sel & ~A3;

assign sd_read_strobe  = ~sync_int &  RWB & sd_sel & ~prog_active;
assign sd_write_strobe = ~sync_int & ~RWB & sd_sel & ~prog_active;

always @(negedge sys_clk or posedge in_reset) begin
    if (in_reset) begin
        ram_en_e000  <= 1'b0;
        mon_wp       <= 1'b0;
        flash_wr_en  <= 1'b0;
        step_en      <= 1'b0;
        brk_trap_en  <= 1'b0;
        slow_mode_en <= 1'b0;
    end else begin
        if (sw_strobe) begin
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
end

// ============================================================================
// 6. KEYBOARD UART RECEIVER (CH9350)
// ============================================================================

reg [1:0] kbd_rx_sync;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        kbd_rx_sync <= 2'b11;
    end else begin
        kbd_rx_sync <= {kbd_rx_sync[0], KBD_RX};
    end
end

wire kbd_rx = kbd_rx_sync[1];

reg [7:0] kbd_payload_oscin;
reg       kbd_new_toggle;
reg       kbd_busy_oscin;
reg [1:0] kbd_ack_sync_oscin;

reg [1:0] kbd_new_sync_cpu;
reg       kbd_ack_toggle_cpu;

assign kbd_start_det = (kbd_rx_state == KBD_IDLE) && (!kbd_rx);

wire [15:0] kbd_tick_limit = (kbd_rx_state == KBD_START) ? KBD_HALF_TICKS :
                                                           KBD_FULL_TICKS;
wire        kbd_tick       = (kbd_baud_ctr == kbd_tick_limit);

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        kbd_baud_ctr <= 16'd0;
    end else if (kbd_rx_state == KBD_IDLE) begin
        kbd_baud_ctr <= 16'd0;
    end else if (kbd_tick) begin
        kbd_baud_ctr <= 16'd0;
    end else begin
        kbd_baud_ctr <= kbd_baud_ctr + 1'b1;
    end
end

wire kbd_read_active = ~sync_int & RWB & blk_kbd & ~prog_active;

assign kbd_data_oe  = kbd_read_active & sys_clk;
assign kbd_data_out = kbd_irq_flag ? kbd_data_reg : 8'hFF;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        kbd_ack_sync_oscin <= 2'b00;
    end else begin
        kbd_ack_sync_oscin <= {kbd_ack_sync_oscin[0], kbd_ack_toggle_cpu};
    end
end

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        kbd_rx_state      <= KBD_IDLE;
        kbd_bit_cnt       <= 5'd0;
        kbd_shift_reg     <= 8'h00;
        kbd_payload_oscin <= 8'h00;
        kbd_new_toggle    <= 1'b0;
        kbd_busy_oscin    <= 1'b0;
    end else begin
        if (kbd_ack_sync_oscin[1] == kbd_new_toggle) begin
            kbd_busy_oscin <= 1'b0;
        end

        case (kbd_rx_state)
        KBD_IDLE: begin
            if (kbd_start_det) begin
                kbd_rx_state <= KBD_START;
                kbd_bit_cnt  <= 5'd0;
            end
        end
        KBD_START: begin
            if (kbd_tick) begin
                if (!kbd_rx) begin
                    kbd_rx_state  <= KBD_DATA;
                    kbd_bit_cnt   <= 5'd0;
                    kbd_shift_reg <= 8'h00;
                end else begin
                    kbd_rx_state <= KBD_IDLE;
                end
            end
        end
        KBD_DATA: begin
            if (kbd_tick) begin
                kbd_shift_reg <= {kbd_rx, kbd_shift_reg[7:1]};
                kbd_bit_cnt   <= kbd_bit_cnt + 1'b1;
                if (kbd_bit_cnt >= 5'd7) begin
                    kbd_rx_state <= KBD_STOP;
                    kbd_bit_cnt  <= 5'd0;
                end
            end
        end
        KBD_STOP: begin
            if (kbd_tick) begin
                if (kbd_rx) begin
                    if (!kbd_busy_oscin || (kbd_ack_sync_oscin[1] == kbd_new_toggle)) begin
                        kbd_payload_oscin <= kbd_shift_reg;
                        kbd_new_toggle    <= ~kbd_new_toggle;
                        kbd_busy_oscin    <= 1'b1;
                    end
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

always @(negedge sys_clk or posedge in_reset) begin
    if (in_reset) begin
        kbd_new_sync_cpu   <= 2'b00;
        kbd_ack_toggle_cpu <= 1'b0;
        kbd_irq_flag       <= 1'b0;
        kbd_data_reg       <= 8'h00;
    end else begin
        kbd_new_sync_cpu <= {kbd_new_sync_cpu[0], kbd_new_toggle};
        if (kbd_read_active) begin
            kbd_irq_flag <= 1'b0;
        end
        if (kbd_new_sync_cpu[1] != kbd_ack_toggle_cpu) begin
            kbd_data_reg       <= kbd_payload_oscin;
            kbd_irq_flag       <= 1'b1;
            kbd_ack_toggle_cpu <= kbd_new_sync_cpu[1];
        end
    end
end

assign IRQ4B_N = ((kbd_irq_flag | sd_irq_flag) && !prog_active) ? 1'b0 : 1'b1;

// ============================================================================
// 7. LINEAR MEMORY MAPPING & CHIP SELECT LOGIC
// ============================================================================

// 2 MB Linear SRAM space: $000000-$1FFFFF (Banks $00-$1F)
wire sram_bank_valid = (full_addr_hi[7:5] == 3'b000);

// 512 KB Linear Flash space: $200000-$27FFFF (Banks $20-$27, Native Mode)
wire flash_linear_space = native_mode & (full_addr_hi[7:3] == 5'b00100);

// Bank $00 Monitor Boot Overlay: $00E000-$00FFFF
wire boot_mon_space = bank_00 & A15 & A14 & A13;

// High address lines
// Boot overlay ($00E000-$00FFFF) reads Flash Bank 0 ($20E000-$20FFFF -> A18..16 = 000)
wire normal_flash_a16 = flash_linear_space ? full_addr_hi[0] : 1'b0;
wire normal_flash_a17 = flash_linear_space ? full_addr_hi[1] : 1'b0;
wire normal_flash_a18 = flash_linear_space ? full_addr_hi[2] : 1'b0;

wire normal_ram_a16   = full_addr_hi[0];
wire normal_ram_a17   = full_addr_hi[1];
wire normal_ram_a18   = full_addr_hi[2];

// Flash Chip Select:
//   1. Boot overlay reads in $00E000-$00FFFF while ram_en_e000 == 0
//   2. Linear Flash ($200000-$27FFFF): reads always, writes when flash_wr_en == 1
wire rom_selected  = (boot_mon_space & ~ram_en_e000 & RWB) |
                     (flash_linear_space & (RWB | flash_wr_en));
wire normal_rom_cs = ~rom_selected;

// Bank $00 Peripheral Chip Selects (io_region is already gated by bank_00)
wire via_base         = io_region & A11 & ~A10 & ~A9 & ~A8; // $00A800-$00A8FF
wire normal_via_cs_n  = ~(via_base & ~A7 & ~A6);            // $00A800-$00A83F
wire normal_t_cs_n = ~(via_base & ~A7 &  A6);            // $00A840-$00A87F

wire uart_sel         = io_region & A11 & ~A10 & ~A9 & A8;  // $00A900-$00A9FF
wire normal_uart_cs   = ~uart_sel;

wire via_selected     = ~normal_via_cs_n | ~normal_t_cs_n;
wire periph_selected  = via_selected | uart_sel | blk_kbd | sd_sel;

// SRAM Selection:
//   Active across $000000-$1FFFFF except where Flash read or Bank $00 peripheral overrides.
//   Note: Writes to $00E000-$00FFFF while ram_en_e000==0 select SRAM (write-through!),
//   and mon_wp inhibits WEB below.
wire ram_selected = sram_bank_valid & ~rom_selected & ~periph_selected;

wire [1:0] ram_chip_index = full_addr_hi[4:3];

wire normal_ram_cs0 = ~(ram_selected & (ram_chip_index == 2'd0));
wire normal_ram_cs1 = ~(ram_selected & (ram_chip_index == 2'd1));
wire normal_ram_cs2 = ~(ram_selected & (ram_chip_index == 2'd2));
wire normal_ram_cs3 = ~(ram_selected & (ram_chip_index == 2'd3));

// ============================================================================
// 8. STROBES, NMI & BRK TRAP
// ============================================================================

wire mem_bus_hold = mode_eff & legacy_mode & ~uart_sel;
wire normal_oeb   = ~(RWB & (sys_clk | mem_bus_hold));

// Inhibit WEB on Config Reg writes ($00A000-$00A07F) and write-protected Monitor RAM ($00E000-$00FFFF)
wire mon_wp_inhibit = boot_mon_space & mon_wp;
wire normal_web     = ~(sys_clk & ~RWB & ~cfg_sw_write & ~mon_wp_inhibit);

// NMI single-step ($0000-$9FFF)
wire nmi_user_addr = ~A15 | (~A14 & ~A13);

wire nmi_req = step_en
             & sync_int
             & nmi_user_addr
             & step_ph2_allow
             & !in_reset
             & !prog_active
             & !brk_halt_reg;

always @(negedge sys_clk or posedge in_reset) begin
    if (in_reset) begin
        nmi_req_d <= 1'b0;
        nmi_pulse <= 1'b0;
    end else begin
        nmi_req_d <= nmi_req;
        if (nmi_req && !nmi_req_d) begin
            nmi_pulse <= 1'b1;
        end else if (nmi_pulse) begin
            nmi_pulse <= 1'b0;
        end
    end
end

// BRK trap halt & STEP_BTN release
reg [1:0] step_btn_sys_sync;
reg       step_btn_sys_d;

always @(negedge sys_clk or posedge in_reset) begin
    if (in_reset) begin
        step_btn_sys_sync <= 2'b00;
        step_btn_sys_d    <= 1'b0;
    end else begin
        step_btn_sys_sync <= {step_btn_sys_sync[0], STEP_BTN};
        step_btn_sys_d    <= step_btn_sys_sync[1];
    end
end

wire step_btn_sys      = step_btn_sys_sync[1];
wire step_btn_sys_rise = step_btn_sys & ~step_btn_sys_d;
wire brk_op            = (D_bus == 8'h00);

always @(negedge sys_clk or posedge in_reset) begin
    if (in_reset) begin
        brk_halt_reg <= 1'b0;
    end else begin
        if (brk_trap_en && cpu_running && sync_int && brk_op && !flash_wr_en) begin
            brk_halt_reg <= 1'b1;
        end
        if (brk_halt_reg && step_btn_sys_rise) begin
            brk_halt_reg <= 1'b0;
        end
    end
end

wire final_in_reset = in_reset;

// ============================================================================
// 9. SLOW CLOCK GENERATOR & GLITCH-FREE HANDOVER
// ============================================================================

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        slow_counter <= 24'd0;
        slow_clk_reg <= 1'b0;
    end else begin
        if (slow_counter >= 24'd3_999_999) begin
            slow_counter <= 24'd0;
            slow_clk_reg <= ~slow_clk_reg;
        end else begin
            slow_counter <= slow_counter + 1'b1;
        end
    end
end

wire is_user_space  = ~A15 | (~A14 & ~A13);
wire target_is_slow = slow_mode_en & is_user_space & legacy_mode;

wire active_src_low = clk_sel_reg ? ~slow_clk_reg : ~sys_clk_raw;
wire target_src_low = target_is_slow ? ~slow_clk_reg : ~sys_clk_raw;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        handover_state <= HO_IDLE;
        clk_sel_reg    <= 1'b0;
    end else begin
        case (handover_state)
        HO_IDLE: begin
            if (target_is_slow != clk_sel_reg) begin
                handover_state <= HO_WAIT_OLD_L;
            end
        end
        HO_WAIT_OLD_L: begin
            if (active_src_low) begin
                handover_state <= HO_FORCE_LOW;
            end
        end
        HO_FORCE_LOW: begin
            if (target_src_low) begin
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

wire handover_active = (handover_state != HO_IDLE);

// ============================================================================
// 10. OUTPUT MULTIPLEXERS
// ============================================================================

wire sys_ph2_base = clk_sel_reg ? slow_clk_reg : sys_clk_raw;
wire sys_ph2_int  = (final_in_reset || prog_active || brk_halt_reg || !step_ph2_allow || handover_active || sd_wait_hold)
                    ? 1'b0
                    : sys_ph2_base;

// Glitch-free SYS_PH2 auto-wait for $00A0E4/$00A0E5 stream accesses
// Evaluated during PHI2 low (bank byte is on D_bus in Native mode)
wire bank_00_next   = legacy_mode ? 1'b1 : (D_bus == 8'h00);
wire sd_stream_next = bank_00_next & A15 & ~A14 & A13 & ~A12 &
                      ~A11 & ~A10 & ~A9 & ~A8 &
                      A7 & A6 & A5 & ~A4 & ~A3 &
                      A2 & ~A1 & ~sync_int;

always @(posedge OSCIN or posedge in_reset) begin
    if (in_reset) begin
        sd_wait_hold <= 1'b0;
    end else if (!sd_wait_hold) begin
        if (!sys_ph2_int && sd_stream_next && sd_need_wait) begin
            sd_wait_hold <= 1'b1;
        end
    end else begin
        // Release only while base clock is low to prevent runt SYS_PH2 pulses
        if (!sd_need_wait && !sys_ph2_base) begin
            sd_wait_hold <= 1'b0;
        end
    end
end

assign SYS_PH2 = sys_ph2_int;
assign RESB    = ~final_in_reset;
assign NMIB    = (prog_active || final_in_reset || brk_halt_reg) ? 1'b1 : ~nmi_pulse;

assign RAM_CS0    = prog_active ? 1'b1 : normal_ram_cs0;
assign RAM_CS1    = prog_active ? 1'b1 : normal_ram_cs1;
assign RAM_CS2_N  = prog_active ? 1'b1 : normal_ram_cs2;
assign RAM_CS3_N  = prog_active ? 1'b1 : normal_ram_cs3;
assign VIA_CS_N   = prog_active ? 1'b1 : normal_via_cs_n;
assign T_CS_N     = prog_active ? 1'b1 : normal_t_cs_n;
assign UART_CS    = prog_active ? 1'b1 : normal_uart_cs;
assign RAM_A16    = prog_active ? 1'b0 : normal_ram_a16;
assign RAM_A17    = prog_active ? 1'b0 : normal_ram_a17;
assign RAM_A18    = prog_active ? 1'b0 : normal_ram_a18;

assign ROM_CS     = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b1 : normal_rom_cs;
assign OEB        = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b1 : normal_oeb;
assign WEB        = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b1 : normal_web;

assign FLASH_A16  = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b0 : normal_flash_a16;
assign FLASH_A17  = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b0 : normal_flash_a17;
assign FLASH_A18  = prog_flash_highz ? 1'bz : prog_flash_inactive ? 1'b0 : normal_flash_a18;

assign Debug_LED_N = (sys_clk && !final_in_reset && !brk_halt_reg) ? 1'b0 : 1'b1;

// ============================================================================
// 11. CPU DATA BUS DRIVER
// ============================================================================

assign D = (sd_data_oe | kbd_data_oe) ?
           (sd_data_oe ? sd_data_out : kbd_data_out) :
           8'hzz;

// ============================================================================
// 12. SD CARD CONTROLLER INSTANCE ($00A0E0-$00A0E7)
// ============================================================================

sd_spi_controller u_sd_card (
    .oscin       (OSCIN),
    .sys_ph2     (sys_ph2_int),
    .in_reset    (in_reset),
    .prog_active (prog_active),

    .sd_sel      (sd_sel),
    .sd_read     (sd_read_strobe),
    .sd_write    (sd_write_strobe),
    .rwb         (RWB),

    .A2          (A2),
    .A1          (A1),
    .A0          (A0),

    .D_in        (D_bus),
    .D_out       (sd_data_out),
    .D_oe        (sd_data_oe),

    .sd_need_wait(sd_need_wait),
    .sd_irq      (sd_irq_flag),

    .SD_CS_N     (SD_CS_N),
    .SD_CLK      (SD_CLK),
    .SD_MOSI     (SD_MOSI),
    .SD_MISO     (SD_MISO)
);

endmodule


// ============================================================================
// SD CARD SPI CONTROLLER MODULE ($00A0E0-$00A0E7)
// Phase 2: 2-Byte Double Buffer + OSCIN 8 MHz SPI Engine + SYS_PH2 Auto-Wait
// ============================================================================
module sd_spi_controller (
    input  wire        oscin,
    input  wire        sys_ph2,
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
    output wire        SD_CLK,
    output wire        SD_MOSI,
    input  wire        SD_MISO
);

    localparam [1:0] SPI_IDLE      = 2'd0;
    localparam [1:0] SPI_WAIT_RISE = 2'd1;
    localparam [1:0] SPI_WAIT_FALL = 2'd2;

    // 2-byte double buffer: tx_hold + tx_shift, rx_shift + rx_hold
    reg [7:0]  tx_hold;
    reg [7:0]  rx_hold;
    reg        tx_hold_full;
    reg        rx_hold_full;

    reg        enable_reg;
    reg        cs_reg;
    reg        sd_error;
    reg [4:0]  clk_div_reg;

    reg [1:0]  spi_state;
    reg [4:0]  spi_cnt;
    reg        spi_clk_reg;
    reg        mosi_reg;
    reg [2:0]  bit_cnt;
    reg [7:0]  tx_shift;
    reg [7:0]  rx_shift;

    // Synchronous edge detect on gated SYS_PH2 in OSCIN domain
    reg        ph2_d;
    wire       ph2_fall = ~ph2_d & sys_ph2; // Sample at end of 1st OSCIN tick of SYS_PH2 high (valid D_in)

    // Register decode inside $00A0E0-$00A0E7
    wire sel_data   = sd_sel & ~A2 & ~A1 & ~A0; // $A0E0
    wire sel_stat   = sd_sel & ~A2 & ~A1 &  A0; // $A0E1
    wire sel_clk    = sd_sel & ~A2 &  A1 & ~A0; // $A0E2
    wire sel_cnt    = sd_sel & ~A2 &  A1 &  A0; // $A0E3
    wire sel_stream = sd_sel &  A2 & ~A1;       // $A0E4 & $A0E5 (16-bit stream)

    wire rd_data   = sd_read  & sel_data;
    wire rd_stat   = sd_read  & sel_stat;
    wire rd_clk    = sd_read  & sel_clk;
    wire rd_cnt    = sd_read  & sel_cnt;
    wire rd_stream = sd_read  & sel_stream;

    wire wr_data   = sd_write & (sel_data | sel_stream);
    wire wr_stat   = sd_write & sel_stat;
    wire wr_clk    = sd_write & sel_clk;

    wire flush_cmd = ph2_fall & wr_stat & D_in[4];

    wire sd_busy   = (spi_state != SPI_IDLE);
    wire sd_active = enable_reg & cs_reg;

    wire tx_empty  = ~tx_hold_full;
    wire tx_full   =  tx_hold_full;
    wire rx_empty  = ~rx_hold_full;

    // Auto-wait request: stall SYS_PH2 on $A0E4/$A0E5 until hold register is ready
    assign sd_need_wait = sd_active & (rwb ? (~rx_hold_full & (sd_busy | tx_hold_full)) : tx_hold_full);

    assign sd_irq = rx_hold_full | sd_error;
    assign D_oe   = sd_read & sys_ph2 & ~prog_active;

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

    wire [7:0] sd_count = {3'b000, rx_hold_full, 3'b000, tx_hold_full};

    assign D_out =
        (rd_data | rd_stream) ? (rx_empty ? 8'hFF : rx_hold) :
        rd_stat               ? sd_status :
        rd_clk                ? {3'b000, clk_div_reg} :
        rd_cnt                ? sd_count :
        8'hFF;

    assign SD_CS_N = sd_active ? 1'b0 : 1'b1;
    assign SD_CLK  = sd_active ? spi_clk_reg : 1'b0;
    assign SD_MOSI = sd_active ? mosi_reg : 1'b1;

    always @(posedge oscin or posedge in_reset) begin
        if (in_reset) begin
            ph2_d        <= 1'b0;
            tx_hold      <= 8'hFF;
            rx_hold      <= 8'hFF;
            tx_hold_full <= 1'b0;
            rx_hold_full <= 1'b0;

            enable_reg   <= 1'b0;
            cs_reg       <= 1'b0;
            sd_error     <= 1'b0;
            clk_div_reg  <= 5'd9;

            spi_state    <= SPI_IDLE;
            spi_cnt      <= 5'd0;
            spi_clk_reg  <= 1'b0;
            mosi_reg     <= 1'b1;
            bit_cnt      <= 3'd0;
            tx_shift     <= 8'd0;
            rx_shift     <= 8'd0;
        end else begin
            ph2_d <= sys_ph2;

            // --- CPU Bus Register Accesses (qualified on falling edge of gated SYS_PH2) ---
            if (ph2_fall) begin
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
                    enable_reg <= D_in[0];
                    cs_reg     <= D_in[1];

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

            // --- SPI Master Engine (Mode 0, 8 MHz OSCIN domain) ---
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
                        mosi_reg     <= tx_hold[7];
                        spi_state    <= SPI_WAIT_RISE;
                    end
                end
                SPI_WAIT_RISE: begin
                    if (spi_cnt == clk_div_reg) begin
                        spi_cnt     <= 5'd0;
                        spi_clk_reg <= 1'b1;
                        rx_shift    <= {rx_shift[6:0], SD_MISO};
                        spi_state   <= SPI_WAIT_FALL;
                    end else begin
                        spi_cnt <= spi_cnt + 1'b1;
                    end
                end
                SPI_WAIT_FALL: begin
                    if (spi_cnt == clk_div_reg) begin
                        spi_cnt     <= 5'd0;
                        spi_clk_reg <= 1'b0;
                        if (bit_cnt == 3'd7) begin
                            if (!rx_hold_full || (ph2_fall && (rd_data || rd_stream))) begin
                                rx_hold      <= rx_shift;
                                rx_hold_full <= 1'b1;
                            end else begin
                                sd_error <= 1'b1;
                            end

                            // Back-to-back reload without IDLE gap
                            if (tx_hold_full) begin
                                tx_shift     <= tx_hold;
                                tx_hold_full <= 1'b0;
                                rx_shift     <= 8'd0;
                                bit_cnt      <= 3'd0;
                                mosi_reg     <= tx_hold[7];
                                spi_state    <= SPI_WAIT_RISE;
                            end else begin
                                spi_state <= SPI_IDLE;
                            end
                        end else begin
                            bit_cnt   <= bit_cnt + 1'b1;
                            mosi_reg  <= tx_shift[6];
                            tx_shift  <= {tx_shift[6:0], 1'b0};
                            spi_state <= SPI_WAIT_RISE;
                        end
                    end else begin
                        spi_cnt <= spi_cnt + 1'b1;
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
