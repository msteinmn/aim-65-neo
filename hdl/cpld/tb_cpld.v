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
    wire       VIA_CS_N, T_CS_N, UART_CS;
    wire       FLASH_A16, FLASH_A17, FLASH_A18, RAM_A16, RAM_A17, RAM_A18;
    wire       BA0, BA1, BA2, BA3, BA4, BA5, BA6, BA7;
    wire       IRQ4B_N, Debug_LED_N;
    wire       SD_CS_N, SD_CLK, SD_MOSI;
    wire       SD_MISO;

    wire [7:0] BA = {BA7, BA6, BA5, BA4, BA3, BA2, BA1, BA0};

    AIM65_control_4D dut (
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
        .VIA_CS_N(VIA_CS_N), .T_CS_N(T_CS_N), .UART_CS(UART_CS),
        .FLASH_A16(FLASH_A16), .FLASH_A17(FLASH_A17), .FLASH_A18(FLASH_A18),
        .RAM_A16(RAM_A16), .RAM_A17(RAM_A17), .RAM_A18(RAM_A18),
        .BA0(BA0), .BA1(BA1), .BA2(BA2), .BA3(BA3),
        .BA4(BA4), .BA5(BA5), .BA6(BA6), .BA7(BA7),
        .KBD_RX(KBD_RX), .IRQ4B_N(IRQ4B_N), .Debug_LED_N(Debug_LED_N),
        .SD_MISO(SD_MISO), .SD_CS_N(SD_CS_N), .SD_CLK(SD_CLK), .SD_MOSI(SD_MOSI)
    );

    // 8 MHz OSCIN (125 ns period)
    always #62.5 OSCIN = ~OSCIN;

    // Clean SPI Mode 0 Slave: shifts out 0xA0, 0xA1, 0xA2, ...
    reg [7:0] slave_tx_byte  = 8'hA0;
    reg [7:0] slave_tx_shift = 8'hA0;
    reg [2:0] slave_bit      = 3'd0;

    assign SD_MISO = SD_CS_N ? 1'b1 : slave_tx_shift[7];

    always @(negedge SD_CLK or posedge SD_CS_N) begin
        if (SD_CS_N) begin
            slave_bit      <= 3'd0;
            slave_tx_shift <= slave_tx_byte;
        end else if (slave_bit == 3'd7) begin
            slave_bit      <= 3'd0;
            slave_tx_byte  <= slave_tx_byte + 8'h01;
            slave_tx_shift <= slave_tx_byte + 8'h01;
        end else begin
            slave_bit      <= slave_bit + 3'd1;
            slave_tx_shift <= {slave_tx_shift[6:0], 1'b0};
        end
    end

    // Glitch monitor: SYS_PH2 high pulse must never be < 100 ns
    time ph2_rise_t = 0;
    integer runt_errors = 0;
    always @(posedge SYS_PH2) ph2_rise_t = $time;
    always @(negedge SYS_PH2) begin
        if (RESB && ($time - ph2_rise_t) < 100) begin
            $display("[FAIL] Runt SYS_PH2 high pulse: %0t ns", $time - ph2_rise_t);
            runt_errors = runt_errors + 1;
        end
    end

    integer errors = 0;

    task check(input cond, input [8*64-1:0] msg);
        begin
            if (!cond) begin
                $display("[FAIL] %0s", msg);
                errors = errors + 1;
            end
        end
    endtask

    // Generic 24-bit CPU bus cycle helpers
    task bus_write(input [7:0] bank, input [15:0] addr, input [7:0] val);
        begin
            @(negedge SYS_PH2);
            A = addr; RWB = 0; VPA = 0; VDA = 1;
            d_drv = bank; d_en = 1;
            @(posedge SYS_PH2);
            #10 d_drv = val;
            @(negedge SYS_PH2);
            #5 d_en = 0;
        end
    endtask

    task bus_read(input [7:0] bank, input [15:0] addr, output [7:0] val);
        begin
            @(negedge SYS_PH2);
            A = addr; RWB = 1; VPA = 0; VDA = 1;
            d_drv = bank; d_en = 1;
            @(posedge SYS_PH2);
            #5 d_en = 0;
            #60 val = D;
            @(negedge SYS_PH2);
        end
    endtask

    // Start a bus cycle and stop mid-PHI2-high so caller can inspect CS/OEB/WEB/BA
    task bus_probe(input [7:0] bank, input [15:0] addr, input is_read);
        begin
            @(negedge SYS_PH2);
            A = addr; RWB = is_read; VPA = 0; VDA = 1;
            d_drv = bank; d_en = 1;
            @(posedge SYS_PH2);
            #30;
        end
    endtask

    // Bit-bang 1 byte on KBD_RX at 115200 baud (70 OSCIN ticks/bit)
    task kbd_send_byte(input [7:0] b);
        integer k;
        begin
            KBD_RX = 1'b0; // Start bit
            repeat (70) @(posedge OSCIN);
            for (k = 0; k < 8; k = k + 1) begin
                KBD_RX = b[k];
                repeat (70) @(posedge OSCIN);
            end
            KBD_RX = 1'b1; // Stop bit
            repeat (70) @(posedge OSCIN);
        end
    endtask

    // Watchdog (2 ms)
    initial begin
        #2000000;
        $display("[FAIL] WATCHDOG timeout at %0t ns", $time);
        $fatal(1);
    end

    reg [7:0] rval;
    integer   i;

    initial begin
        // Reset sequence
        RST_REQ_N = 0;
        repeat (10) @(posedge OSCIN);
        RST_REQ_N = 1;
        wait (RESB == 1'b1);
        repeat (4) @(posedge SYS_PH2);

        // ====================================================================
        // 1. LINEAR 2.5 MB MEMORY MAP & BANK LATCHING
        // ====================================================================
        bus_probe(8'h03, 16'h1234, 1);
        check(BA === 8'h03 && RAM_CS0 === 1'b0 && RAM_CS1 === 1'b1 && ROM_CS === 1'b1, "Bank $03 -> RAM_CS0");
        check({RAM_A18, RAM_A17, RAM_A16} === 3'b011, "Bank $03 -> RAM_A18..16 = 011");

        bus_probe(8'h0A, 16'h1234, 1);
        check(RAM_CS0 === 1'b1 && RAM_CS1 === 1'b0 && RAM_CS2_N === 1'b1, "Bank $0A -> RAM_CS1");

        bus_probe(8'h15, 16'h1234, 1);
        check(RAM_CS2_N === 1'b0 && RAM_CS3_N === 1'b1, "Bank $15 -> RAM_CS2_N");

        bus_probe(8'h1F, 16'h1234, 1);
        check(RAM_CS3_N === 1'b0 && ROM_CS === 1'b1, "Bank $1F -> RAM_CS3_N");

        // Linear Flash $20-$27 (read allowed, write blocked while flash_wr_en=0)
        bus_probe(8'h25, 16'h4000, 1);
        check(ROM_CS === 1'b0 && RAM_CS0 === 1'b1 && {FLASH_A18, FLASH_A17, FLASH_A16} === 3'b101, "Bank $25 read -> ROM_CS");
        bus_probe(8'h25, 16'h4000, 0);
        check(ROM_CS === 1'b1, "Bank $25 write blocked when flash_wr_en=0");

        // Unmapped $28-$FF
        bus_probe(8'h40, 16'h0000, 1);
        check(ROM_CS === 1'b1 && RAM_CS0 === 1'b1 && RAM_CS1 === 1'b1 && RAM_CS2_N === 1'b1 && RAM_CS3_N === 1'b1, "Bank $40 unmapped");

        // Emulation Mode forces Bank $00
        E_FLAG = 1;
        bus_probe(8'h1F, 16'h1234, 1);
        check(BA === 8'h00 && RAM_CS0 === 1'b0 && RAM_CS3_N === 1'b1, "E_FLAG=1 forces Bank $00");
        E_FLAG = 0;

        // ====================================================================
        // 2. BANK $00 PERIPHERALS (AND NON-MIRRORING IN BANK $01)
        // ====================================================================
        bus_probe(8'h00, 16'hA800, 1);
        check(VIA_CS_N === 1'b0 && T_CS_N === 1'b1 && UART_CS === 1'b1 && RAM_CS0 === 1'b1, "$00A800 -> VIA_CS_N");
        bus_probe(8'h00, 16'hA840, 1);
        check(T_CS_N === 1'b0 && VIA_CS_N === 1'b1 && RAM_CS0 === 1'b1, "$00A840 -> T_CS_N");
        bus_probe(8'h00, 16'hA900, 1);
        check(UART_CS === 1'b0 && RAM_CS0 === 1'b1, "$00A900 -> UART_CS");
        bus_probe(8'h01, 16'hA800, 1);
        check(VIA_CS_N === 1'b1 && RAM_CS0 === 1'b0, "$01A800 -> SRAM (no I/O mirror)");

        // ====================================================================
        // 3. CONFIG REGISTERS & BOOT OVERLAY ($00E000-$00FFFF)
        // ====================================================================
        // Default: RAM_EN_E000=0 -> $00E000 reads Flash, writes SRAM
        bus_probe(8'h00, 16'hE000, 1);
        check(ROM_CS === 1'b0 && RAM_CS0 === 1'b1, "Boot overlay read -> Flash");
        bus_probe(8'h00, 16'hE000, 0);
        check(ROM_CS === 1'b1 && RAM_CS0 === 1'b0 && WEB === 1'b0, "Boot overlay write-through -> SRAM");

        // Enable RAM_EN_E000=1 and MON_WP=1 via Config Reg 1 ($00A000)
        bus_write(8'h00, 16'hA000, 8'h03);
        bus_probe(8'h00, 16'hE000, 1);
        check(ROM_CS === 1'b1 && RAM_CS0 === 1'b0, "RAM_EN_E000=1 -> SRAM read");
        bus_probe(8'h00, 16'hE000, 0);
        check(WEB === 1'b1, "MON_WP=1 inhibits WEB on $00E000");

        // Enable FLASH_WR_EN=1 via Config Reg 2 ($00A040)
        bus_write(8'h00, 16'hA040, 8'h01);
        bus_probe(8'h25, 16'h4000, 0);
        check(ROM_CS === 1'b0 && WEB === 1'b0, "FLASH_WR_EN=1 allows Bank $25 write");
        bus_write(8'h00, 16'hA040, 8'h00);

        // ====================================================================
        // 4. KEYBOARD UART RECEIVER (CH9350 @ 115200 BAUD)
        // ====================================================================
        d_en = 0;
        check(IRQ4B_N === 1'b1, "IRQ4B_N idle high before KBD RX");
        kbd_send_byte(8'h5A);
        repeat (6) @(posedge SYS_PH2);
        check(IRQ4B_N === 1'b0, "IRQ4B_N asserted after KBD RX");
        bus_read(8'h00, 16'hA080, rval);
        check(rval === 8'h5A, "KBD read $00A080 returned 0x5A");
        repeat (2) @(posedge SYS_PH2);
        check(IRQ4B_N === 1'b1, "IRQ4B_N cleared after KBD read");

        // ====================================================================
        // 5. TEENSY BUS ARBITRATION FSM (BUS_REQ_N / BUS_ACK_N)
        // ====================================================================
        BUS_REQ_N = 0;
        repeat (45) @(posedge OSCIN);
        check(BUS_ACK_N === 1'b0, "BUS_ACK_N asserted");
        check(CPU_BE === 1'b0 && SYS_PH2 === 1'b0, "CPU_BE=0 and SYS_PH2=0 during bus grant");
        check(ROM_CS === 1'bz && OEB === 1'bz && WEB === 1'bz, "Flash/OEB/WEB tri-stated during bus grant");
        check(RAM_CS0 === 1'b1 && VIA_CS_N === 1'b1 && UART_CS === 1'b1, "SRAM/Peripherals inactive during bus grant");
        BUS_REQ_N = 1;
        repeat (45) @(posedge OSCIN);
        check(BUS_ACK_N === 1'b1 && CPU_BE === 1'b1, "Bus arbitration released cleanly");
        repeat (4) @(posedge SYS_PH2);

        // ====================================================================
        // 6. SD CARD SPI CONTROLLER (PHASE 2/3 DOUBLE BUFFER + AUTO-WAIT)
        // ====================================================================
        bus_read(8'h00, 16'hA0E2, rval);
        check(rval === 8'd9, "SD default clk_div=9");
        bus_read(8'h00, 16'hA0E1, rval);
        check((rval & 8'h61) === 8'h21, "SD default status rx_empty=1 tx_empty=1");
        check(SD_CS_N === 1'b1, "SD_CS_N high after reset");

        bus_write(8'h00, 16'hA0E2, 8'h00); // 4 MHz SCLK
        bus_write(8'h00, 16'hA0E1, 8'h13); // flush + EN + CS
        check(SD_CS_N === 1'b0, "SD_CS_N low after EN+CS");

        // Prime 2-byte double buffer ($FF x 2), stream-read 6 bytes alternating $A0E4/$A0E5
        bus_write(8'h00, 16'hA0E0, 8'hFF);
        bus_write(8'h00, 16'hA0E0, 8'hFF);
        for (i = 0; i < 6; i = i + 1) begin
            bus_read(8'h00, (i & 1) ? 16'hA0E5 : 16'hA0E4, rval);
            if (rval !== (8'hA0 + i)) begin
                $display("[FAIL] SD stream byte %0d: expected 0x%02x, got 0x%02x", i, 8'hA0 + i, rval);
                errors = errors + 1;
            end
        end
        // Drain final 2 primed bytes from $A0E0
        for (i = 6; i < 8; i = i + 1) begin
            rval = 8'h20;
            while (rval & 8'h20) bus_read(8'h00, 16'hA0E1, rval);
            bus_read(8'h00, 16'hA0E0, rval);
            if (rval !== (8'hA0 + i)) begin
                $display("[FAIL] SD drain byte %0d: expected 0x%02x, got 0x%02x", i, 8'hA0 + i, rval);
                errors = errors + 1;
            end
        end

        if (runt_errors != 0) errors = errors + runt_errors;

        if (errors == 0) begin
            $display("[PASS] All 6 CPLD RTL subsystems verified (0 errors)!");
        end else begin
            $display("[FAIL] %0d error(s) detected", errors);
            $fatal(1);
        end
        $finish;
    end
endmodule
