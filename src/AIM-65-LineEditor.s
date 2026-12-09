; *******************************
; ***    AIM TEXT EDITOR      ***
; ***      05/01/78           ***
; *******************************

        #include "AIM-65-Monitor-RevB-equates.h"

        .section line_editor_rom, root

        .public LINE_EDIT_ENTRY, LINE_REENTR_ENTRY

        .extern MON_FAR_CRLF, MON_FAR_FROM, MON_FAR_TO, MON_FAR_WRITAZ
        .extern MON_FAR_BLANK2, MON_FAR_LDAY, MON_FAR_SADDR, MON_FAR_CLR
        .extern MON_FAR_OUTALL, MON_FAR_PROMPT, MON_FAR_WHEREO, MON_FAR_WHEREI
        .extern MON_FAR_RCHTTY, MON_FAR_DU11, MON_FAR_DU13, MON_FAR_LL
        .extern MON_FAR_READ_RUB, MON_FAR_READ, MON_FAR_OUTPUT, MON_FAR_QM
        .extern MON_FAR_EQUAL, MON_FAR_PSL, MON_FAR_DONE, MON_FAR_GCNT
        .extern MON_FAR_ED_GETC, MON_FAR_BSNEW_BASIC, MON_FAR_TOPNO
        .extern COMIN, MEMERR

; R=READ FROM ANY INPUT DEVICE
; I=INSERT A LINE FORM INPUT DEV
; K=DELETE A LINE
; U=GO UP ONE LINE
; D=O DOWN ONE LINE
; L=LIST LINES TO OUTPUT DEV
; T=GO TO TO OF TEXT
; B=GO TO BOTTOM OF TEXT
; F=FIND STRING
; C=CHANGE STRING TO NEW STRING
; Q=QUIT EDITOR
; (SPACE)=DISPLAY CURRENT LINE

; ***** E COMMAND-EDITOR ENTRY (FROM MONITOR) *****
LINE_EDIT_ENTRY:          JSL MON_FAR_CRLF
               LDY #EMSG1-EMSG1
               JSR .kbank KEP_EDITOR ; START UP MSG
               JSL MON_FAR_CRLF
EDIO$          JSL MON_FAR_FROM
               BCS EDIO$
               LDA CKSUM       ; IS CLR IF ADDR WAS INPUTTED
               BEQ EDI_NODEF$
               JSL MON_FAR_WRITAZ ; OUTPUT DEFAULT ADDR (0200)
EDI_NODEF$:
               LDX #1
EDI1$          LDA ADDR,X
               STA dp:TEXT,X
               STA dp:BOTLN,X
               STA S1,X        ; FOR MEMORY TEST
               DEX
               BPL EDI1$
               JSL MON_FAR_BLANK2
EDI2$          JSL MON_FAR_TO ; END
               BCS EDI2$
               JSL MON_FAR_TOPNO ; TRANSF TEXT TO ADDR FRO RAM CHECK
               LDA CKSUM       ; IS CLR IF ADDR WAS INPUTTED
               BEQ EDI4$       ; BRNCH IF NOT DEFAULT VALUE
               JSR .kbank SAVNOW
EDI3$          JSR .kbank EDI$ ; CARRY IS SET IF NO RAM THERE
               BCC EDI3$
               LDA #0          ; SET UPPER LIMIT TO BEGINNING....
               STA ADDR        ; OF PAGE
               JSL MON_FAR_WRITAZ ; OUTPUT DEFAULT VALUE ,UPPER LIMIT
EDI4$          LDA ADDR
               STA dp:END
               LDA ADDR+1
               STA dp:END+1
               JSR .kbank SAVNOW
; NOW SEE IF MEMORY IS THERE
EDI5$          JSR .kbank EDI$
               BCC EDI5$
               LDA dp:END+1    ; CMP WITH END
               CMP ADDR+1
               BEQ EDI7$
               BCS EDI8$
EDI6$          JSL MON_FAR_TOPNO ; RESTORE NOWLN
               LDA #0
               STA (dp:NOWLN),Y   ; END OF TEXT MARKER
               JSL MON_FAR_CRLF
               LDA #'R'        ; FORCE READ COMMAND
               JMP .kbank ENTRY

EDI7$          LDA dp:END         ; IF ZERO MEM IS OK
               BEQ EDI6$
EDI8$          LDA #0
               STA ADDR
               JMP long:MEMERR ; NO MEMORY FOR THOSE LIMITS

EDI$:          LDA ADDR+1
               CMP #0xA0           ; User RAM ends at $9FFF ($A000+ is I/O / ROM)
               BCS EDI_ROM$        ; >= $A000 -> Carry Set (end of RAM)

               LDY #0              ; CHCK IF MEMORY WRITES
               LDA #.byte0 ADDR    ; GET BYTE ADDR BY ADDR,ADDR+1
               JSL MON_FAR_LDAY ; SIMULATE LDA (ADDR),Y
               PHA                 ; SAVE IT
               LDA #0xAA           ; SET THIS PATTERN
               JSL MON_FAR_SADDR ; CHCK IT
               BNE EDI2B$
               PLA
               JSL MON_FAR_SADDR ; RESTORE CHR
               INC ADDR+1          ; NEXT PAGE
               CLC                 ; IT WROTE
               RTS

EDI2B$:        SEC                 ; DIDN'T WRITE
               PLA
               RTS

EDI_ROM$:      SEC                 ; Reached $A000 I/O / ROM boundary
               RTS

; ***** T COMMAND-REENTRY EDITOR *****
; RE-ENTRY POINT,TEXT ALREADY THERE
LINE_REENTR_ENTRY:        JSL MON_FAR_CRLF ; (CR) IF PRI ON
TP:            JSL MON_FAR_TOPNO ; GO TO TOP
               JMP .kbank INO3A ; DISPLAY LINE

; ***** U COMMAND-UP LINE *****
; GO UP ONE LINE BUT....
; DOWN IN ADDRESSING MEMORY
DNNO:          JSR .kbank ATTOP ; THIS RTN DOESN'T PRINT
               BCC DOW1$       ; NOT TOP
               JSR .kbank PLNE ; ARE AT TOP
               JMP .kbank ERRO

DOW1$          LDY #0
               JSR .kbank SUB ; DECREMENT NOWLN PAST (CR)
DOW2$          JSR .kbank SUB
               JSR .kbank ATTOP
               BCS UP4
               LDA (dp:NOWLN),Y
               CMP #CR
               BNE DOW2$
               JMP .kbank AD1

; ***** D COMMAND-DOWN LINE *****
; GO DOWN ONE LINE BUT....
; UP IN ADDRESSING MEMORY
UP:            JSR .kbank UPNO
               JSR .kbank PLNE ; DISPLAY LINE & CHCK BOTTOM
               JSR .kbank ATBOT
               BCC UP4
               LDY #EMSG2-EMSG1   ; PRINT 'END'
               JMP .kbank KEP_EDITOR

UPNO:          LDY #0
               JSR .kbank ATBOT
               BCC UP1$
               JMP .kbank ENDERR

UP1$           LDA (dp:NOWLN),Y
               BEQ UP4
               INY
               CMP #CR
               BNE UP1$
               TYA
               JSR .kbank ADDA ; ADD LENGTH TO CURRENT LINE
UP4            RTS

; ***** B COMMAND-GO TO BOTTOM *****
BT:            JSR .kbank SETBOT

; START U-COMMAND HERE
DOWN:          JSR .kbank DNNO ; U COMMAND

; ***** (SPACE) COMMAND-DISPLAY CURRENT LINE *****
PLNE:          LDY #0          ; PRINT CURRENT LINE
PO2$           LDA (dp:NOWLN),Y
               BEQ PO1$        ; PAST END ?
               CMP #CR         ; DONE?
               BEQ PO1$
               JSL MON_FAR_OUTALL ; PUT IT SOMEWHERE
               STA DIBUFF,Y
               INY
               JMP .kbank PO2$

PO1$           STY dp:LENGTH
               STY dp:OLDLEN
PO3:           LDY OUTFLG      ; ONE MORE (CR) FOR TAPE
               CPY #CR
               BEQ PO0$
               JSL MON_FAR_CRLF ; TO OUTPUT DEV
               RTS

PO0$           JSL MON_FAR_CRLF ; (CR), & DON'T CLR DISPL
               RTS

; ***** K COMMAND-KILL LINE *****
; DELETE CURRENT LINE
DLNE:          JSR .kbank KIFLG ; CLR K OR I COMM FLG
               NOP
               NOP
               NOP
               JSR .kbank PLNE
               JSR .kbank ATBOT
               BCS PLNE        ; AT END OF TEXT
               LDY #0
               STY dp:LENGTH
               JSR .kbank REPLAC ; KILL LINE
               JMP .kbank PLNE

; ***** I COMMAND-INSERT LINE *****
IN:            JSR .kbank INL
               JSR .kbank UP ; DISPLAY NEXT LINE DOWN
               JMP .kbank ERRO ; IF AT BOTTOM PRINT 'END'

INL:           JSR .kbank KIFLG ; CLR K OR I COMM FLG
               LDY #0          ; GET LINE INTO DIBUFF
               STY dp:OLDLEN
               JSL MON_FAR_PROMPT
               JSL MON_FAR_CLR
;
INO2:          JSL MON_FAR_ED_GETC ; Case-preserving terminal read with echo
               CMP #RUB         ; Backspace ($08)?
               BNE INO2_CHK0$
               CPY #0           ; Already at start of line?
               BEQ INO2         ; Yes -> ignore BS
               DEY              ; Step back in DIBUFF
               JSL MON_FAR_BSNEW_BASIC ; Erase char on terminal ($08, ' ', $08)
               JMP .kbank INO2 ; Read next char

INO2_CHK0$:    CMP #0
               BEQ PAT17A$
               JMP .kbank INO2A$ ; NEITHER, CONTINUE

PAT17A$        JSL MON_FAR_ED_GETC ; SKIP ON ZEROS
               CMP #RUB         ; UNTIL RUB
               BNE PAT17A$
PAT17B$        JMP .kbank INO2 ; GO BACK

INO2A$         CMP #LF
               BEQ INO2
               CMP #CR
               BEQ INO3$
               CPY #60         ; DO NOT INCR Y IF 60
               BCS INO3B$
               STA DIBUFF,Y
               INY
               CPY #60
               BNE INO2        ; CONTIN , DISP WONT ALLOW > 60 CHR
INO3B$         LDY #60         ; SET Y TO MAX OF 60
               LDA #0x01
               ORA PRIFLG      ; DO NOT OUTPUT TO PRI ANY MORE
               STA PRIFLG      ; OTHERWISE CLOBBERS BUFFER
               STY CURPOS
               BNE INO2        ; GO BACK
INO3$          STY dp:LENGTH
               CPY #0          ; FIRST CHAR?
               BNE INO5
               LDA COUNT       ; K OR I COMM FLG ?
               BNE INO5        ; BRANCH IF C COMMAND
               JSL MON_FAR_CRLF ; (CR) IF PRI PNTR DIFF FROM 0

INO3A:         JSR .kbank PLNE ; DISPLAY NEXT LINE DOWN
               JSR .kbank UPNO ; PRINT 'END' IF BOTTOM
               JSR .kbank DNNO
               JMP .kbank ERRO

INO5           JSR .kbank REPLAC ; INSERT HE LINE
               JSL MON_FAR_CRLF ; (CR) IF PRI PTR NOT 0
               RTS

; ***** R COMMAND-READ LINE *****
; READ TEXT FROM ANY INPUT DEVICE UNTIL
; TWO CONSECUTIVE (CR) ARE ENCOUNTERED
INPU:          JSL MON_FAR_WHEREI ; Prompt IN= (T=SD-Card, CR/Space=Terminal)
               JSL MON_FAR_CRLF
INPU1$         JSR .kbank INL
               JSR .kbank UPNO ; NEXT LINE
               JMP .kbank INPU1$

; ***** L COMMAND-LIST LINES *****
; PRINT FROM HERE N LINES TO ACTIVE OUTPUT DEV
LST:           JSL MON_FAR_PSL ; PRINT '/'
               JSL MON_FAR_GCNT ; GET LINES COUNT
               JSL MON_FAR_CRLF
               JSL MON_FAR_WHEREO ; WHERE TO
               JMP .kbank LSTO2$ ; ONE MORE LINE

LSTO1$         JSL MON_FAR_RCHTTY
               JSL MON_FAR_DONE
               BEQ LST3$
LSTO2$         JSR .kbank PLNE
               JSR .kbank UPNO ; NEXT LINE
               JSR .kbank ATBOT
               BCC LSTO1$      ; NO
LST3$          JSR .kbank PO3 ; ONE MORE CRLF FOR TAPE
               JSL MON_FAR_DU11 ; CLOSE SD-CARD OUTPUT FILE IF OUTFLG == 'T'
               JMP .kbank ENDERR

; ***** F COMMAN-FIND STRING *****
; FIND STRING AND PRINT LINE TO TERMINAL
FCHAR:         JSR .kbank FCH
FCHA1:         LDA CURPOS      ; SAVE BUFFER PNTR
               PHA
               JSL MON_FAR_CLR ; CLEAR DISP PNTR
               JSR .kbank PLNE
               PLA
               STA CURPOS
               RTS
; FIND A CHARACTER STRING
FCH:           LDY #0
               JSL MON_FAR_PROMPT
FC1            JSL MON_FAR_READ_RUB ; GET THE CHARACTER
               CMP #0xD         ; REUSE OLD ARGUMENT??
               BNE FC3
               CPY #0          ; FIRST CHAR?
               BNE FC3
FC2:           JSR .kbank UPNO ; NEXT LINE DOWN
               JMP .kbank FC5

FC3            CMP #CR         ; DONE
               BEQ FC4$
               STA STRING,Y    ; no dp addressing for STA ,y
               INY
               CPY #20         ; MAX LENGTH
               BNE FC1
               JMP .kbank ERROR

FC4$           JSL MON_FAR_CRLF ; CLEAR DISPLAY
               STY STIY+2      ; COUNT OF CHARACTERS
FC5            LDY #0
               STY CURPOS      ; STRAT AT BEGINNING OF LINENTR IS
FC6$           LDY CURPOS      ; CLOBBER
               LDX #0
FC7$           LDA (dp:NOWLN),Y ; GET THE CHARACTER
               BNE FC8$        ; NOT AT END
               JMP .kbank ENDERR

FC8$           CMP #CR         ; END OF LINE
               BEQ FC2
               CMP dp:STRING,X
               BEQ FC9$
               INC CURPOS
               JMP .kbank FC6$

FC9$           INY
               INX
               CPX STIY+2      ; DONE?
               BNE FC7$
               RTS

; ***** Q COMMAND-EXIT EDITOR *****
; EXIT THE TEXT EDITOR NEATLY
STOP:          JSL MON_FAR_CRLF
               JMP long:COMIN

; ***** C COMMAND-CHANGE STRING *****
; CHANGE STRING TO ANOTHER STRING IN A LINE
CHNG:          JSR .kbank CFLG ; SET C COMMAND FLG
               JSR .kbank FCHAR ; FIND CORRECT LINE
CHN1$          JSL MON_FAR_READ ; IS (CR) IF OK
               CMP #CR
               BEQ CHN2$
               JSR .kbank FC2 ; TRY NEXT ONE
               JSR .kbank FCHA1 ; SHOW LINE
               JMP .kbank CHN1$

CHN2$          LDA STIY+2      ; GET CHAR COUNT
               STA dp:OLDLEN   ; GET READY FRO REPLAC
               LDA CURPOS      ; PNTR TO BEGINNING OF STRING
               PHA             ; SAVE IT
               JSR .kbank ADDA ; ADD TO NOWLN (LINE PNTR)
               JSL MON_FAR_CLR ; CLEAR DISP
               LDY #M3-EMSG1      ; PRINT 'TO'
               JSR .kbank KEP_EDITOR
               LDY #0
               JSR .kbank INO2 ; GET NEW STRING & REPLAC
               PLA
               TAX
               BEQ CHN4$
CHN3$          JSR .kbank SUB ; RESTORE NOWLN WHERE IT WAS
               DEX
               BNE CHN3$
CHN4$          JMP .kbank PLNE ; DISPLAY THE CHANGED LINE

; THE FOLLOWING ARE SUBROUTINES USED BY COMMANDS
CFLG:          LDA #1          ; SET FLG FOR C COMMAND
               BNE KI2
KIFLG          LDA #0          ; CLR K OR I COMMAND FLG
KI2            STA COUNT
               RTS

SETBOT:        LDA dp:BOTLN    ; SET CURRENT LINE TO BOTTOM
               LDX dp:BOTLN+1
               STA dp:SAVE
               STX dp:SAVE+1
               STA dp:NOWLN
               STX dp:NOWLN+1
               RTS

RESNOW:        LDA ADDR        ; RESTORE CURRENT LINE ADDRESS
               STA dp:NOWLN
               LDA ADDR+1
               STA dp:NOWLN+1
               RTS

; SEE CURRENT LINE AT TOP (C SET IF SO)
ATTOP:         LDA dp:NOWLN
               CMP dp:TEXT
               BNE ATO1
               LDA dp:NOWLN+1
               CMP dp:TEXT+1
               BNE ATO1
               SEC
               RTS

; SEE IF CURRENT LINE AT BOTTOM (C SET IF SO)
ATBOT:         LDA dp:NOWLN
               LDX dp:NOWLN+1
               CMP dp:BOTLN
               BNE ATO1
               CPX dp:BOTLN+1
               BNE ATO1
ATO2           SEC
               RTS
ATO1           CLC
               RTS

; SEE IF WE RAN PAST END OF BUFFER LIMIT
ATEND:         LDA dp:BOTLN
               LDX dp:BOTLN+1
               CPX dp:END+1       ; HIGH BYTE > OR = ?
               BCC ATO1
               BNE ATO2
               CMP dp:END         ; LOW BYTE > OR = ?
               BCC ATO1
               BCS ATO2

; SAVE CURRENT LINE (dp:NOWLN) IN S1
NOWS1:         LDA dp:NOWLN
               LDX dp:NOWLN+1
               JMP .kbank ADDS1A

ADDRS1:        LDA ADDR
               LDX ADDR+1
ADDS1A:        STA S1
               STX S1+1
               RTS

; SUBTRACT ONE FROM CURRENT LINE (NOWLN)
SUB:           DEC dp:NOWLN
               LDA dp:NOWLN
               CMP #0xFF
               BNE SUB1$
               DEC dp:NOWLN+1
SUB1$          RTS

; ADD ACC TO CURRENT LINE (NOWLN)
AD1:           LDA #1
ADDA:          CLC
               ADC dp:NOWLN
               STA dp:NOWLN
               BCC ADDA1$
               INC dp:NOWLN+1
ADDA1$         RTS

SAVNOW:        LDA dp:NOWLN    ; SAVE CURRENT LINE INTO ADDR
               STA ADDR
               LDA dp:NOWLN+1
               STA ADDR+1
REP2           RTS

; MOVE CURRENT TEXT AROUND TO HAVE
; SPACE TO PUT IN THE NEW BUFFER
REPLAC:        LDY dp:LENGTH
               CPY dp:OLDLEN   ; COMPARE OLD AND NEW LENGTHS
               BNE R2W         ; BRANCH IF DIFF
               BEQ R87         ; LENGTHS ARE EQUAL.  JUST REPLACE
R8:            LDA #CR
               STA (dp:NOWLN),Y
               JSR .kbank GOGO

; LENGTH = OLDLEN
R87:           DEY
               CPY #0xFF
               BEQ REP2
R88$           LDA DIBUFF,Y
               STA (dp:NOWLN),Y
               JSR .kbank GOGO
               DEY
               BPL R88$
               RTS
R2W            BCS R100        ; LENGTH > OLDLEN

; LENGTH < OLDLEN
               JSR .kbank SAVNOW ; PUT NOWLN INTO ADDR
               JSR .kbank ADDRS1 ; PUT IT IN S1 ALSO
               LDA dp:OLDLEN
               SEC
               SBC dp:LENGTH   ; GET DIFFERENCE IN LENGTHS
               LDY dp:LENGTH
               BNE RQP$
               LDX COUNT       ; C-COMM ?
               BNE RQP$        ; YES, JUMP
               ADC #0          ; INCLUDE (CR)
RQP$           PHA
               CLC
               ADC S1
               STA S1
               BCC R6
               INC S1+1
R6             LDA #.byte0 S1
               JSL MON_FAR_LDAY
               STA (dp:NOWLN),Y   ; .... AND MOVE IT UP (DOWN IN ADDR)
               JSR .kbank GOGO
               TAX
               LDA S1
               CMP dp:BOTLN       ; DOBE ??
               BNE R5
               LDA S1+1
               CMP dp:BOTLN+1
               BEQ R7
R5             JSR .kbank AD1
               INC S1
               BNE R55$
               INC S1+1
R55$           JMP .kbank R6

R7:            JSR .kbank RESNOW ; RESTORE NOWLN
               PLA             ; RESTORE DIFFERENCE
               STA CPIY        ; SAVE IT
               LDA dp:BOTLN
               SEC
               SBC CPIY        ; AND SUBTRACT IT FROM BOTTOM
               STA dp:BOTLN
               BCS R9
               DEC dp:BOTLN+1
R9:            LDA COUNT       ; C COMM OR K ,I COMM ?
               BNE R10
               LDY dp:LENGTH
               BNE R11
R10            LDY dp:LENGTH
               BNE R87A
               RTS
R11            JMP .kbank R8
R87A           JMP .kbank R87

; LENGTH > OLDLEN
R100:          LDA dp:LENGTH   ; NEW LINE IS LONGER
               SEC
               SBC dp:OLDLEN
               LDY dp:OLDLEN
               BNE R101$       ; ALREADY HAVE ROOM FOR CR
               ADC #0          ; ADD ONE TO DIFFERENCE
R101$          PHA
               JSR .kbank SAVNOW ; NOWLN ITNO S1
               JSR .kbank SETBOT
               LDY #0
R102$          LDA (dp:NOWLN),Y
               CMP #0
               BEQ R108$
               JSR .kbank AD1
               JMP .kbank R102$

R108$          PLA
               PHA
               CLC
               ADC dp:BOTLN    ; ADD DIFFERENCE TO END
               STA dp:BOTLN    ; STORE NEW END
               BCC R103$
               INC dp:BOTLN+1
R103$          JSR .kbank ATEND
               BCC R107$
               LDA dp:SAVE     ; RESTORE OLD BOTTOM
               STA dp:BOTLN
               LDA dp:SAVE+1
               STA dp:BOTLN+1
               JMP .kbank ENDERR ; RAN PAST BUFFER END

R107$          JSR .kbank NOWS1 ; SAVE CURRENT END
               PLA
               CLC
               ADC dp:NOWLN
               STA dp:NOWLN
               BCC R104$
               INC dp:NOWLN+1
R104$          LDA #.byte0 S1
               JSL MON_FAR_LDAY
               STA (dp:NOWLN),Y
               JSR .kbank GOGO
               LDA S1
               CMP ADDR
               BNE R105$
               LDA S1+1
               CMP ADDR+1      ; BACK WHERE WE STARTED ??
               BEQ R106$       ; BRANCH IF DONE
R105$          JSR .kbank SUB
               DEC S1
               LDA S1
               CMP #0xFF
               BNE R1051$
               DEC S1+1
R1051$         JMP .kbank R104$

R106$          JSR .kbank RESNOW
               JMP .kbank R9

; SEE IF IT WROTE INTO MEMORY
GOGO:          CMP (dp:NOWLN),Y
               BEQ GOGO1$
; MOVE ADDRESS
               LDA dp:NOWLN
               STA ADDR
               LDA dp:NOWLN+1
               STA ADDR+1
               JMP long:MEMERR

GOGO1$         RTS             ; OK

; In ENDERR (Editor end-of-buffer / end-of-list):
ENDERR:        JSL MON_FAR_DU11 ; Close SD output file if open
               JSL MON_FAR_DU13 ; Close SD input file if open
               JSL MON_FAR_CLR ; CLEAR PNTR
               LDY #EMSG2-EMSG1   ; PRINT 'END'
               JSR .kbank KEP_EDITOR
               JSR .kbank DNNO ; BACK UP TO LAST LINE
               JSL MON_FAR_CRLF
               JMP .kbank ERRO

ERROR          JSL MON_FAR_LL
               JSL MON_FAR_QM
ERRO           JSL MON_FAR_CLR
               LDX #0xFF
COM            .equ ERRO
               TXS
               JSL MON_FAR_LL ; I/O TO TERMINAL (KB,D/P OR TTY)
               CLD
               JSR .kbank COMM
               JMP .kbank COM

; GET EDITOR COMMANDS & DECODE
COMM:          LDX #0
                               ; READ A CHAR WITH '=( )'
               JSL MON_FAR_READ ; READ & ECHO WITH CARROTS
               PHA
               JSL MON_FAR_EQUAL
               LDA #'<'
               JSL MON_FAR_OUTPUT
               PLA
               PHA
               CMP #CR
               BEQ PATC8C$
               JSL MON_FAR_OUTPUT
PATC8C$        LDA #'>'
               JSL MON_FAR_OUTPUT
               PLA

ENTRY:         LDX #COMCN1
CD02$          CMP long:COMTBL,X    ; COMPARE WITH ALL ALLOWABLE COMMANDS
               BEQ CFND1       ; MATCH ,SO PROCESS COMMAND
               DEX
               BPL CD02$
               JSL MON_FAR_QM ; NOT IN LIST ,SO NOT LEGAL COMMAND
               JSL MON_FAR_CRLF
               JMP .kbank ERRO

CFND1:                         ; (CR) & START DECODING COMMAND
               JSL MON_FAR_CRLF ; DECODE COMMAND
               TXA             ; SAVE INDEX
               ASL A
               TAX
               LDA long:JTBL,X      ; PART OF ENTRY
               STA S1
               LDA long:JTBL+1,X
               STA S1+1
               JMP (S1)


; MREAD, TOPNO, ADDRS1 remain resident in Bank $00 MonitorROM

; ============================================================================
; SUBROUTINE: KEP_EDITOR - PRINT MESSAGE FROM TABLE
; ----------------------------------------------------------------------------
; DESCRIPTION: Outputs characters from the message table starting at
;              index Y until a byte with MSB=1 is encountered. The MSB is
;              stripped before output, serving as an end-of-string marker.
; INPUT:       Y = Offset from M1 base address
; OUTPUT:      None (Side effect: Prints to active output device via OUTPUT)
; PRESERVES:   X (Y is modified during execution)
; ============================================================================
KEP_EDITOR:    PHX
               TYX
KEP_ED_LOOP$:  LDA long:EMSG1,X ; Load next character from Bank $20 table
               PHA             ; Save original byte (with MSB flag)
               AND #0x7F       ; Strip off MSB (data mask)
               JSL MON_FAR_OUTPUT ; Send character to output device
               INX             ; Advance to next character in table
               PLA             ; Retrieve saved original byte
               BPL KEP_ED_LOOP$ ; If MSB was 0, continue loop; else return
               PLX
               RTS             ; Return when terminator found

COMCN1         .equ 11
; COMMAND TABLE
COMTBL:        .ascii "K RIUDLTBFQC"
JTBL:
               .byte .byte0 DLNE, .byte1 DLNE
               .byte .byte0 PLNE, .byte1 PLNE
               .byte .byte0 INPU, .byte1 INPU
               .byte .byte0 IN, .byte1 IN
               .byte .byte0 DOWN, .byte1 DOWN
               .byte .byte0 UP, .byte1 UP
               .byte .byte0 LST, .byte1 LST
               .byte .byte0 TP, .byte1 TP
               .byte .byte0 BT, .byte1 BT
               .byte .byte0 FCHAR, .byte1 FCHAR
               .byte .byte0 STOP, .byte1 STOP
               .byte .byte0 CHNG, .byte1 CHNG

;-----------------------------------------------------------------------------
; Text editor messages
;-----------------------------------------------------------------------------
EMSG1:          .ascii "EDITO"
                .byte 0xD2                 ; "EDITOR" ('R' | 0x80)
EMSG2:          .ascii "EN"
                .byte 0xC4                 ; "END" ('D' | 0x80)
M3:             .ascii "TO"
                .byte EQS                  ; "TO=" prompt
