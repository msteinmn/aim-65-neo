# 16 MHz master oscillator (62.5 ns period -> 8 / 4 / 2 / 1 MHz SYS_PH2)
create_clock -name OSCIN -period 62.500 [get_ports {OSCIN}]

# Registered SYS_PH2 fastest mode (8 MHz = OSCIN / 2)
create_generated_clock -name SYS_PH2_REG \
    -source [get_ports {OSCIN}] -divide_by 2 [get_registers {sys_ph2_reg}]
create_generated_clock -name SYS_PH2_OUT \
    -source [get_registers {sys_ph2_reg}] [get_ports {SYS_PH2}]

derive_clock_uncertainty

# Asynchronous operator/external inputs and status LED
set_false_path -from [get_ports {RST_REQ_N STEP_BTN MODE_SEL CKSEL0 CKSEL1 BUS_REQ_N KBD_RX}]
set_false_path -to   [get_ports {Debug_LED}]

# Conservative 65C816 bus timing budgets referenced to OSCIN (16 MHz)
set_input_delay  -clock OSCIN -max 25.0 [get_ports {A* D* RWB VPA VDA RDY E_FLAG SD_MISO}]
set_input_delay  -clock OSCIN -min  2.0 [get_ports {A* D* RWB VPA VDA RDY E_FLAG SD_MISO}]
set_output_delay -clock OSCIN -max 15.0 [get_ports {SYS_PH2 RESB NMIB CPU_BE BUS_ACK_N OEB WEB}]
set_output_delay -clock OSCIN -max 15.0 [get_ports {ROM_CS RAM_CS* VIA_CS_N T_CS_N COPROC_CS_N UART_CS}]
set_output_delay -clock OSCIN -max 15.0 [get_ports {BA* D* IRQ4B_N SD_CS_N RTC_CS_N SD_CLK SD_MOSI}]
set_output_delay -clock OSCIN -min  0.0 [get_ports {SYS_PH2 RESB NMIB CPU_BE BUS_ACK_N OEB WEB}]
set_output_delay -clock OSCIN -min  0.0 [get_ports {ROM_CS RAM_CS* VIA_CS_N T_CS_N COPROC_CS_N UART_CS}]
set_output_delay -clock OSCIN -min  0.0 [get_ports {BA* D* IRQ4B_N SD_CS_N RTC_CS_N SD_CLK SD_MOSI}]
