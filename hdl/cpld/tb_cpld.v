`timescale 1ns/1ps

module tb_cpld;
    reg        OSCIN = 0;
    reg        RST_REQ_N = 0;
    reg        STEP_BTN = 0;
    reg        MODE_SEL = 0;
    reg        CKSEL0 = 0;
    reg        CKSEL1 = 0;
    reg        VPA = 0;
    reg        VDA = 1;
    reg        RDY = 1;
    reg        RWB = 1;
    reg        E_FLAG = 0;
    reg [15:0] A = 16'h0000;
    reg        BUS_REQ_N = 1;
    reg        KBD_RX = 1;

    reg [7:0]  d_drv = 8'h00;
    reg        d_en  = 0;
    wire [7:0] D = d_en ? d_drv : 8'hzz;

    wire       BUS_ACK_N, SYS_PH2, RESB, NMIB, CPU_BE;
    wire       OEB, WEB, ROM_CS, RAM_CS0, RAM_CS1, RAM_CS2_N, RAM_CS3_N;
    wire       VIA_CS_N, T_CS_N, COPROC_CS_N, UART_CS;
    wire       BA0, BA1, BA2, BA3, BA4, BA5, BA6, BA7;
    wire       IRQ4B_N, Debug_LED;
    wire       SD_CS_N, RTC_CS_N, SD_CLK, SD_MOSI;
    wire       SD_MISO;

    wire [7:0] BA = {BA7, BA6, BA5, BA4, BA3, BA2, BA1, BA0};

    // Fast slow-clock divider in simulation so 1 Hz handover runs in microseconds
    AIM65_control_4D #(
        .SLOW_HALF_TICKS(24'd15)
    ) dut (
        .OSCIN(OSCIN), .RST_REQ_N(RST_REQ_N),
        .STEP_BTN(STEP_BTN), .MODE_SEL(MODE_SEL),
        .CKSEL0(CKSEL0), .CKSEL1(CKSEL1),
        .VPA(VPA), .VDA(VDA), .RDY(RDY), .RWB(RWB), .E_FLAG(E_FLAG),
        .D(D),
        .A0(A[0]), .A1(A[1]), .A2(A[2]), .A3(A[3]),
        .A4(A[4]), .A5(A[5]), .A6(A[6]), .A7(A[7]),
        .A8(A[8]), .A9(A[9]), .A10(A[10]), .A11(A[11]),
        .A12(A[12]), .A13(A[13]), .A14(A[14]), .A15(A[15]),
        .BUS_REQ_N(BUS_REQ_N), .BUS_ACK_N(BUS_ACK_N),
        .SYS_PH2(SYS_PH2), .RESB(RESB), .NMIB(NMIB), .CPU_BE(CPU_BE),
        .OEB(OEB), .WEB(WEB), .ROM_CS(ROM_CS),
        .RAM_CS0(RAM_CS0), .RAM_CS1(RAM_CS1), .RAM_CS2_N(RAM_CS2_N), .RAM_CS3_N(RAM_CS3_N),
        .VIA_CS_N(VIA_CS_N), .T_CS_N(T_CS_N), .COPROC_CS_N(COPROC_CS_N), .UART_CS(UART_CS),
        .BA0(BA0), .BA1(BA1), .BA2(BA2), .BA3(BA3),
        .BA4(BA4), .BA5(BA5), .BA6(BA6), .BA7(BA7),
        .KBD_RX(KBD_RX), .IRQ4B_N(IRQ4B_N), .Debug_LED(Debug_LED),
        .SD_MISO(SD_MISO), .SD_CS_N(SD_CS_N), .RTC_CS_N(RTC_CS_N),
        .SD_CLK(SD_CLK), .SD_MOSI(SD_MOSI)
    );

    // 16 MHz OSCIN (62.5 ns period)
    always #31.25 OSCIN = ~OSCIN;

    // Optional VCD dump: vvp tb_cpld.vvp +vcd=build/cpld/tb_cpld.vcd
    reg [8*128-1:0] vcd_path;
    initial begin
        if ($value$plusargs("vcd=%s", vcd_path)) begin
            $dumpfile(vcd_path);
            $dumpvars(0, tb_cpld);
        end
    end

    // SPI Mode 0 Slave (SD Card): shifts out 0xA0, 0xA1, 0xA2, ...
    reg [7:0] sd_tx_byte  = 8'hA0;
    reg [7:0] sd_tx_shift = 8'hA0;
    reg [2:0] sd_bit      = 3'd0;

    always @(negedge SD_CLK or posedge SD_CS_N) begin
        if (SD_CS_N) begin
            sd_bit      <= 3'd0;
            sd_tx_shift <= sd_tx_byte;
        end else if (sd_bit == 3'd7) begin
            sd_bit      <= 3'd0;
            sd_tx_byte  <= sd_tx_byte + 8'h01;
            sd_tx_shift <= sd_tx_byte + 8'h01;
        end else begin
            sd_bit      <= sd_bit + 3'd1;
            sd_tx_shift <= {sd_tx_shift[6:0], 1'b0};
        end
    end

    // SPI Mode 1 Slave (DS3234 RTC): shifts out 0x5C, 0x5D, ... & captures MOSI
    reg [7:0] rtc_tx_byte  = 8'h5C;
    reg [7:0] rtc_tx_shift = 8'h5C;
    reg [7:0] rtc_rx_shift = 8'h00;
    reg [7:0] rtc_last_rx  = 8'h00;
    reg [2:0] rtc_bit      = 3'd0;
    reg       rtc_miso_reg = 1'b1;

    always @(posedge SD_CLK or posedge RTC_CS_N) begin
        if (RTC_CS_N) begin
            rtc_tx_shift <= rtc_tx_byte;
            rtc_miso_reg <= 1'b1;
        end else begin
            rtc_miso_reg <= rtc_tx_shift[7];
            rtc_tx_shift <= {rtc_tx_shift[6:0], 1'b0};
        end
    end

    always @(negedge SD_CLK or posedge RTC_CS_N) begin
        if (RTC_CS_N) begin
            rtc_bit <= 3'd0;
        end else begin
            rtc_rx_shift <= {rtc_rx_shift[6:0], SD_MOSI};
            if (rtc_bit == 3'd7) begin
                rtc_last_rx <= {rtc_rx_shift[6:0], SD_MOSI};
                rtc_bit     <= 3'd0;
                rtc_tx_byte <= rtc_tx_byte + 8'h01;
                rtc_tx_shift <= rtc_tx_byte + 8'h01;
            end else begin
                rtc_bit <= rtc_bit + 3'd1;
            end
        end
    end

    assign SD_MISO = !SD_CS_N  ? sd_tx_shift[7] :
                     !RTC_CS_N ? rtc_miso_reg   : 1'b1;

    // Glitch monitor: SYS_PH2 high pulse must never be < 55 ns (8 MHz min = 62.5 ns)
    time ph2_rise_t = 0;
    time ph2_fall_t = 0;
    time last_low_dur = 0;
    integer runt_errors = 0;

    always @(posedge SYS_PH2) begin
        ph2_rise_t   = $time;
        last_low_dur = $time - ph2_fall_t;
    end
    always @(negedge SYS_PH2) begin
        ph2_fall_t = $time;
        if (RESB && ($time - ph2_rise_t) < 55) begin
            $display("[FAIL] Runt SYS_PH2 high pulse: %0t ns at %0t", $time - ph2_rise_t, $time);
            runt_errors = runt_errors + 1;
        end
    end

    integer errors = 0;

    task check(input cond, input [8*72-1:0] msg);
        begin
            if (!cond) begin
                $display("[FAIL] %0s (t=%0t)", msg, $time);
                errors = errors + 1;
            end
        end
    endtask

    // Compute current nominal PHI2 high duration (ns) from CKSEL
    function integer ph2_high_ns(input c1, input c0);
        begin
            case ({c1, c0})
                2'b00: ph2_high_ns = 62;
                2'b01: ph2_high_ns = 125;
                2'b10: ph2_high_ns = 250;
                2'b11: ph2_high_ns = 500;
            endcase
        end
    endfunction

    // Realistic 65C816 bus helpers
    task bus_write(input [7:0] bank, input [15:0] addr, input [7:0] val);
        begin
            if (SYS_PH2 !== 1'b0) @(negedge SYS_PH2);
            #10;
            A = addr; RWB = 0; VPA = 0; VDA = 1;
            d_drv = bank; d_en = 1;
            @(posedge SYS_PH2);
            #10 d_drv = val;
            @(negedge SYS_PH2);
            #5 d_en = 0;
        end
    endtask

    // Samples D right before negedge SYS_PH2 (tDSR window) across all clock speeds
    task bus_read(input [7:0] bank, input [15:0] addr, output [7:0] val);
        integer sample_delay;
        begin
            sample_delay = ph2_high_ns(CKSEL1, CKSEL0) - 10;
            if (SYS_PH2 !== 1'b0) @(negedge SYS_PH2);
            #10;
            A = addr; RWB = 1; VPA = 0; VDA = 1;
            d_drv = bank; d_en = 1;
            @(posedge SYS_PH2);
            #5 d_en = 0;
            #(sample_delay - 5) val = D;
            @(negedge SYS_PH2);
        end
    endtask

    task bus_probe(input [7:0] bank, input [15:0] addr, input is_read);
        begin
            if (SYS_PH2 !== 1'b0) @(negedge SYS_PH2);
            #10;
            A = addr; RWB = is_read; VPA = 0; VDA = 1;
            d_drv = bank; d_en = 1;
            @(posedge SYS_PH2);
            #20;
        end
    endtask

    // Bit-bang 1 byte on KBD_RX at 115200 baud (139 OSCIN ticks/bit @ 16 MHz)
    task kbd_send_byte(input [7:0] b);
        integer k;
        begin
            KBD_RX = 1'b0;
            repeat (139) @(posedge OSCIN);
            for (k = 0; k < 8; k = k + 1) begin
                KBD_RX = b[k];
                repeat (139) @(posedge OSCIN);
            end
            KBD_RX = 1'b1;
            repeat (139) @(posedge OSCIN);
        end
    endtask

    // Watchdog (5 ms)
    initial begin
        #5000000;
        $display("[FAIL] WATCHDOG timeout at %0t ns", $time);
        $fatal(1);
    end

    reg [7:0] rval;
    integer   i, spd;
    reg       pre_ba_ok, pre_cs_ok;
    integer   step_pulses;

    initial begin
        RST_REQ_N = 0;
        repeat (10) @(posedge OSCIN);
        RST_REQ_N = 1;
        wait (RESB == 1'b1);
        repeat (4) @(posedge SYS_PH2);

        // ====================================================================
        // 1. LINEAR 2.5 MB MEMORY MAP & PRE-PHI2 TRANSPARENT BANK LATCH
        // ====================================================================
        @(negedge SYS_PH2);
        #15;
        A = 16'h1234; RWB = 1; VPA = 0; VDA = 1;
        d_drv = 8'h03; d_en = 1;
        #10; // Still inside PHI2 LOW: BA and RAM_CS0 must ALREADY be valid!
        pre_ba_ok = (BA === 8'h03);
        pre_cs_ok = (RAM_CS0 === 1'b0 && RAM_CS1 === 1'b1 && ROM_CS === 1'b1);
        check(pre_ba_ok && pre_cs_ok, "Pre-PHI2 bank latch settled BA=$03 & RAM_CS0 before rising edge");
        @(posedge SYS_PH2);
        #10 d_drv = 8'hEE; // Changing D during PHI2 high must NOT alter BA
        #10;
        check(BA === 8'h03 && RAM_CS0 === 1'b0, "Bank latch held $03 during PHI2 high");

        bus_probe(8'h0A, 16'h1234, 1);
        check(RAM_CS0 === 1'b1 && RAM_CS1 === 1'b0 && RAM_CS2_N === 1'b1, "Bank $0A -> RAM_CS1");
        bus_probe(8'h15, 16'h1234, 1);
        check(RAM_CS2_N === 1'b0 && RAM_CS3_N === 1'b1 && BA[2:0] === 3'b101, "Bank $15 -> RAM_CS2_N & BA[2:0]=101");
        bus_probe(8'h1F, 16'h1234, 1);
        check(RAM_CS3_N === 1'b0 && ROM_CS === 1'b1, "Bank $1F -> RAM_CS3_N");

        // Linear Flash $20-$27 + 8 MHz auto-wait verification (low phase >= 120 ns)
        bus_probe(8'h25, 16'h4000, 1);
        check(ROM_CS === 1'b0 && RAM_CS0 === 1'b1 && BA[2:0] === 3'b101, "Bank $25 read -> ROM_CS & BA[2:0]=101");
        check(last_low_dur >= 120, "8 MHz Flash read inserted +62.5 ns low wait state");
        bus_probe(8'h25, 16'h4000, 0);
        check(ROM_CS === 1'b1, "Bank $25 write blocked when flash_wr_en=0");

        bus_probe(8'h40, 16'h0000, 1);
        check(ROM_CS === 1'b1 && RAM_CS0 === 1'b1 && RAM_CS1 === 1'b1 && RAM_CS2_N === 1'b1 && RAM_CS3_N === 1'b1, "Bank $40 unmapped");

        E_FLAG = 1;
        bus_probe(8'h1F, 16'h1234, 1);
        check(BA === 8'h00 && RAM_CS0 === 1'b0 && RAM_CS3_N === 1'b1, "E_FLAG=1 forces Bank $00");
        E_FLAG = 0;

        // ====================================================================
        // 2. BANK $00 PERIPHERALS (INCLUDING COPROC_CS_N, NO MIRRORING)
        // ====================================================================
        bus_probe(8'h00, 16'hA800, 1);
        check(VIA_CS_N === 1'b0 && T_CS_N === 1'b1 && COPROC_CS_N === 1'b1 && RAM_CS0 === 1'b1, "$00A800 -> VIA_CS_N");
        bus_probe(8'h00, 16'hA840, 1);
        check(T_CS_N === 1'b0 && VIA_CS_N === 1'b1 && COPROC_CS_N === 1'b1 && RAM_CS0 === 1'b1, "$00A840 -> T_CS_N");
        bus_probe(8'h00, 16'hA880, 1);
        check(COPROC_CS_N === 1'b0 && VIA_CS_N === 1'b1 && T_CS_N === 1'b1 && RAM_CS0 === 1'b1, "$00A880 -> COPROC_CS_N");
        bus_probe(8'h00, 16'hA900, 1);
        check(UART_CS === 1'b0 && RAM_CS0 === 1'b1, "$00A900 -> UART_CS");
        bus_probe(8'h01, 16'hA880, 1);
        check(COPROC_CS_N === 1'b1 && RAM_CS0 === 1'b0, "$01A880 -> SRAM (no I/O mirror)");

        // ====================================================================
        // 3. CONFIG REGISTERS & COLD-BOOT OVERLAY ($00E000-$00FFFF)
        // ====================================================================
        bus_probe(8'h00, 16'hE000, 1);
        check(ROM_CS === 1'b0 && RAM_CS0 === 1'b1, "Boot overlay read -> Flash");
        bus_probe(8'h00, 16'hE000, 0);
        check(ROM_CS === 1'b1 && RAM_CS0 === 1'b0 && WEB === 1'b0, "Boot overlay write-through -> SRAM");

        bus_write(8'h00, 16'hA000, 8'h03); // RAM_EN_E000=1, MON_WP=1
        bus_probe(8'h00, 16'hE000, 1);
        check(ROM_CS === 1'b1 && RAM_CS0 === 1'b0, "RAM_EN_E000=1 -> SRAM read");
        bus_probe(8'h00, 16'hE000, 0);
        check(WEB === 1'b1, "MON_WP=1 inhibits WEB on $00E000");

        bus_write(8'h00, 16'hA040, 8'h01); // FLASH_WR_EN=1
        bus_probe(8'h25, 16'h4000, 0);
        check(ROM_CS === 1'b0 && WEB === 1'b0, "FLASH_WR_EN=1 allows Bank $25 write");
        bus_write(8'h00, 16'hA040, 8'h00);

        // ====================================================================
        // 4. KEYBOARD UART RECEIVER (CH9350 @ 115200 BAUD / 16 MHz OSCIN)
        // ====================================================================
        d_en = 0;
        check(IRQ4B_N === 1'b1, "IRQ4B_N idle high before KBD RX");
        kbd_send_byte(8'h5A);
        repeat (4) @(posedge SYS_PH2);
        check(IRQ4B_N === 1'b0, "IRQ4B_N asserted after KBD RX");
        bus_read(8'h00, 16'hA080, rval);
        check(rval === 8'h5A, "KBD read $00A080 returned 0x5A");
        repeat (2) @(posedge SYS_PH2);
        check(IRQ4B_N === 1'b1, "IRQ4B_N cleared after KBD read");

        // ====================================================================
        // 5. TEENSY BUS ARBITRATION & BA0-BA2 TRI-STATE CHECK
        // ====================================================================
        BUS_REQ_N = 0;
        repeat (45) @(posedge OSCIN);
        check(BUS_ACK_N === 1'b0, "BUS_ACK_N asserted");
        check(CPU_BE === 1'b0 && SYS_PH2 === 1'b0, "CPU_BE=0 and SYS_PH2=0 during bus grant");
        check(ROM_CS === 1'bz && OEB === 1'bz && WEB === 1'bz, "ROM_CS/OEB/WEB tri-stated during bus grant");
        check(BA0 === 1'bz && BA1 === 1'bz && BA2 === 1'bz, "BA0-BA2 tri-stated for Teensy Flash programming");
        check(RAM_CS0 === 1'b1 && VIA_CS_N === 1'b1 && COPROC_CS_N === 1'b1 && UART_CS === 1'b1, "SRAM/Peripherals inactive during grant");
        BUS_REQ_N = 1;
        repeat (45) @(posedge OSCIN);
        check(BUS_ACK_N === 1'b1 && CPU_BE === 1'b1, "Bus arbitration released cleanly");
        repeat (4) @(posedge SYS_PH2);

        // ====================================================================
        // 6. MULTI-SPEED SD SPI STREAM SWEEP (8 / 4 / 2 / 1 MHz)
        // ====================================================================
        bus_read(8'h00, 16'hA0E2, rval);
        check(rval === 8'd19, "SPI default clk_div=19 (400 kHz @ 16 MHz)");

        for (spd = 0; spd < 4; spd = spd + 1) begin
            {CKSEL1, CKSEL0} = spd[1:0];
            repeat (4) @(posedge SYS_PH2);

            sd_tx_byte  = 8'hA0;
            sd_tx_shift = 8'hA0;
            sd_bit      = 3'd0;
            bus_write(8'h00, 16'hA0E2, (8'd1 << spd) - 8'd1); // 1:1 SCLK:CPU (8/4/2/1 MHz)
            bus_write(8'h00, 16'hA0E1, 8'h13); // Flush + EN + CS + SD (Mode 0)
            check(SD_CS_N === 1'b0 && RTC_CS_N === 1'b1, "SD_CS_N active, RTC_CS_N idle");

            bus_write(8'h00, 16'hA0E0, 8'hFF);
            bus_write(8'h00, 16'hA0E0, 8'hFF);
            for (i = 0; i < 4; i = i + 1) begin
                bus_read(8'h00, (i & 1) ? 16'hA0E5 : 16'hA0E4, rval);
                if (rval !== (8'hA0 + i)) begin
                    $display("[FAIL] SD stream spd=%0d byte %0d: exp 0x%02x got 0x%02x", spd, i, 8'hA0 + i, rval);
                    errors = errors + 1;
                end
            end
            for (i = 4; i < 6; i = i + 1) begin
                begin : sd_drain_poll
                    integer tries;
                    rval = 8'h20;
                    for (tries = 0; (tries < 64) && (rval & 8'h20); tries = tries + 1)
                        bus_read(8'h00, 16'hA0E1, rval);
                    check(!(rval & 8'h20), "SD drain poll timed out (check RX overrun)");
                end
                bus_read(8'h00, 16'hA0E0, rval);
                if (rval !== (8'hA0 + i)) begin
                    $display("[FAIL] SD drain spd=%0d byte %0d: exp 0x%02x got 0x%02x", spd, i, 8'hA0 + i, rval);
                    errors = errors + 1;
                end
            end
            bus_write(8'h00, 16'hA0E1, 8'h10); // Deassert CS + flush
        end
        {CKSEL1, CKSEL0} = 2'b00; // Back to 8 MHz
        repeat (4) @(posedge SYS_PH2);

        // ====================================================================
        // 7. SPI RTC TARGET (RTC_CS_N + MODE 1 CPHA=1 FOR DS3234)
        // ====================================================================
        bus_write(8'h00, 16'hA0E2, 8'h01); // 4 MHz SCLK (DS3234 max)
        bus_write(8'h00, 16'hA0E1, 8'h73); // CPHA=1 + DEV=RTC + FLUSH + EN + CS
        check(RTC_CS_N === 1'b0 && SD_CS_N === 1'b1, "RTC_CS_N active, SD_CS_N idle");
        bus_write(8'h00, 16'hA0E0, 8'h8F); // Send command byte 0x8F to RTC
        rval = 8'h20;
        while (rval & 8'h20) bus_read(8'h00, 16'hA0E1, rval);
        bus_read(8'h00, 16'hA0E0, rval);
        check(rval === 8'h5C && rtc_last_rx === 8'h8F, "SPI Mode 1 RTC RX=0x5C and TX=0x8F verified");
        bus_write(8'h00, 16'hA0E1, 8'h10); // Release RTC_CS_N

        // ====================================================================
        // 8. EXTERNAL RDY=0 WAIT-STATE HOLD (TEENSY / PICO RDY)
        // ====================================================================
        bus_write(8'h00, 16'hA000, 8'h01); // Re-enable RAM_EN_E000 after Test 5 bus-grant reset
        bus_probe(8'h00, 16'hE000, 1);
        check(RAM_CS0 === 1'b0 && ROM_CS === 1'b1, "Test 8 setup: RAM_EN_E000=1");
        @(negedge SYS_PH2);
        #10;
        A = 16'hA000; RWB = 0; VPA = 0; VDA = 1;
        d_drv = 8'h00; d_en = 1;
        RDY = 0; // Hold RDY low during write attempt of 0x00 to Config Reg 1
        @(posedge SYS_PH2);
        #10 d_drv = 8'h00;
        @(negedge SYS_PH2);
        RDY = 1;
        #5 d_en = 0;
        bus_probe(8'h00, 16'hE000, 1);
        check(RAM_CS0 === 1'b0 && ROM_CS === 1'b1, "RDY=0 prevented premature Config Reg 1 overwrite");

        // ====================================================================
        // 9. BRK TRAP HALT & STEP_BTN RELEASE
        // ====================================================================
        bus_write(8'h00, 16'hA040, 8'h04); // BRK_TRAP_EN=1
        if (SYS_PH2 !== 1'b0) @(negedge SYS_PH2);
        #10;
        A = 16'h0200; RWB = 1; VPA = 1; VDA = 1; // sync_int=1
        d_drv = 8'h00; d_en = 1;                 // BRK opcode 0x00
        @(posedge SYS_PH2);
        @(negedge SYS_PH2);
        #5 d_en = 0;
        VPA = 0;
        repeat (6) @(posedge OSCIN);
        check(SYS_PH2 === 1'b0 && Debug_LED === 1'b0, "BRK_TRAP halted SYS_PH2 & Debug_LED");
        STEP_BTN = 1;
        repeat (6) @(posedge OSCIN);
        STEP_BTN = 0;
        @(posedge SYS_PH2);
        #1;
        check(SYS_PH2 === 1'b1 && Debug_LED === 1'b1, "STEP_BTN released BRK_TRAP cleanly");
        bus_write(8'h00, 16'hA040, 8'h00);

        // ====================================================================
        // 10. HARDWARE SINGLE-STEP (MODE_SEL=1 + STEP_BTN)
        // ====================================================================
        MODE_SEL = 1;
        repeat (8) @(posedge OSCIN);
        check(SYS_PH2 === 1'b0, "MODE_SEL=1 halted SYS_PH2");
        step_pulses = 0;
        STEP_BTN = 1;
        repeat (12) begin
            @(posedge OSCIN);
            if (SYS_PH2) step_pulses = step_pulses + 1;
        end
        STEP_BTN = 0;
        repeat (4) begin
            @(posedge OSCIN);
            if (SYS_PH2) step_pulses = step_pulses + 1;
        end
        check(step_pulses == 1, "Single-step emitted exactly 1 SYS_PH2 high tick @ 8 MHz");
        MODE_SEL = 0;
        repeat (4) @(posedge SYS_PH2);

        // ====================================================================
        // 11. SLOW MODE HANDOVER (EMULATION MODE $0000-$9FFF)
        // ====================================================================
        E_FLAG = 1;
        bus_write(8'h00, 16'hA040, 8'h08); // SLOW_MODE_EN=1
        A = 16'h0200; RWB = 1; VPA = 0; VDA = 1;
        repeat (40) @(posedge OSCIN);
        @(posedge SYS_PH2);
        check(last_low_dur >= 900, "Slow mode engaged glitch-free");
        A = 16'hE000; // Monitor space -> fast clock handover back
        repeat (40) @(posedge OSCIN);
        @(posedge SYS_PH2);
        check(last_low_dur < 300, "Fast clock handover back to Monitor space succeeded");
        E_FLAG = 0;

        if (runt_errors != 0) errors = errors + runt_errors;

        if (errors == 0) begin
            $display("[PASS] All 11 CPLD RTL subsystems verified (0 errors, 0 runt pulses)!");
        end else begin
            $display("[FAIL] %0d error(s) detected", errors);
            $fatal(1);
        end
        $finish;
    end
endmodule