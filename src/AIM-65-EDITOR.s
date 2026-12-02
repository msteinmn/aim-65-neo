; *******************************
; ***    AIM TEXT EDITOR      ***
; ***      05/01/78           ***
; *******************************

        #include "AIM-65-Monitor-RevB-equates.h"

        .section monitor_code, text

        .public EDIT, REENTR, MREAD, ADDRS1, TOPNO

        .extern CRLF, FROM, TO, WRITAZ, BLANK2, LDAY, SADDR, CLR
        .extern OUTALL, PROMPT, WHEREO, WHEREI, RCHTTY, DU11, DU13, LL
        .extern READ_RUB, COMIN, READ, OUTPUT, QM, EQUAL, MEMERR, PSL
        .extern DONE, GCNT, ED_GETC, BSNEW_BASIC
        .extern editor_mread_rewind, editor_mread_getc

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
EDIT:          JSR CRLF
               LDY #EMSG1-EMSG1
               JSR KEP_EDITOR         ; START UP MSG
               JSR CRLF
EDIO$          JSR FROM
               BCS EDIO$
               LDA CKSUM       ; IS CLR IF ADDR WAS INPUTTED
               BEQ .+5
               JSR WRITAZ      ; OUTPUT DEFAULT ADDR (0200)
               LDX #1
EDI1$          LDA ADDR,X
               STA dp:TEXT,X
               STA dp:BOTLN,X
               STA S1,X        ; FOR MEMORY TEST
               DEX
               BPL EDI1$
               JSR BLANK2
EDI2$          JSR TO          ; END
               BCS EDI2$
               JSR TOPNO       ; TRANSF TEXT TO ADDR FRO RAM CHECK
               LDA CKSUM       ; IS CLR IF ADDR WAS INPUTTED
               BEQ EDI4$       ; BRNCH IF NOT DEFAULT VALUE
               JSR SAVNOW
EDI3$          JSR EDI$        ; CARRY IS SET IF NO RAM THERE
               BCC EDI3$
               LDA #0          ; SET UPPER LIMIT TO BEGINNING....
               STA ADDR        ; OF PAGE
               JSR WRITAZ      ; OUTPUT DEFAULT VALUE ,UPPER LIMIT
EDI4$          LDA ADDR
               STA dp:END
               LDA ADDR+1
               STA dp:END+1
               JSR SAVNOW
; NOW SEE IF MEMORY IS THERE
EDI5$          JSR EDI$
               BCC EDI5$
               LDA dp:END+1    ; CMP WITH END
               CMP ADDR+1
               BEQ EDI7$
               BCS EDI8$
EDI6$          JSR TOPNO       ; RESTORE NOWLN
               LDA #0
               STA (dp:NOWLN),Y   ; END OF TEXT MARKER
               JSR CRLF
               LDA #'R'        ; FORCE READ COMMAND
               JMP ENTRY

EDI7$          LDA dp:END         ; IF ZERO MEM IS OK
               BEQ EDI6$
EDI8$          LDA #0
               STA ADDR
               JMP MEMERR      ; NO MEMORY FOR THOSE LIMITS

EDI$:          LDA ADDR+1
               CMP #0xA0           ; User RAM ends at $9FFF ($A000+ is I/O / ROM)
               BCS EDI_ROM$        ; >= $A000 -> Carry Set (end of RAM)

               LDY #0              ; CHCK IF MEMORY WRITES
               LDA #.byte0 ADDR    ; GET BYTE ADDR BY ADDR,ADDR+1
               JSR LDAY            ; SIMULATE LDA (ADDR),Y
               PHA                 ; SAVE IT
               LDA #0xAA           ; SET THIS PATTERN
               JSR SADDR           ; CHCK IT
               BNE EDI2B$
               PLA
               JSR SADDR           ; RESTORE CHR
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
REENTR:        JSR CRLF        ; (CR) IF PRI ON
TP:            JSR TOPNO       ; GO TO TOP
               JMP INO3A       ; DISPLAY LINE

; ***** U COMMAND-UP LINE *****
; GO UP ONE LINE BUT....
; DOWN IN ADDRESSING MEMORY
DNNO:          JSR ATTOP       ; THIS RTN DOESN'T PRINT
               BCC DOW1$       ; NOT TOP
               JSR PLNE        ; ARE AT TOP
               JMP ERRO

DOW1$          LDY #0
               JSR SUB         ; DECREMENT NOWLN PAST (CR)
DOW2$          JSR SUB
               JSR ATTOP
               BCS UP4
               LDA (dp:NOWLN),Y
               CMP #CR
               BNE DOW2$
               JMP AD1

; ***** D COMMAND-DOWN LINE *****
; GO DOWN ONE LINE BUT....
; UP IN ADDRESSING MEMORY
UP:            JSR UPNO
               JSR PLNE        ; DISPLAY LINE & CHCK BOTTOM
               JSR ATBOT
               BCC UP4
               LDY #EMSG2-EMSG1   ; PRINT 'END'
               JMP KEP_EDITOR

UPNO:          LDY #0
               JSR ATBOT
               BCC UP1$
               JMP ENDERR

UP1$           LDA (dp:NOWLN),Y
               BEQ UP4
               INY
               CMP #CR
               BNE UP1$
               TYA
               JSR ADDA        ; ADD LENGTH TO CURRENT LINE
UP4            RTS

; ***** B COMMAND-GO TO BOTTOM *****
BT:            JSR SETBOT

; START U-COMMAND HERE
DOWN:          JSR DNNO        ; U COMMAND

; ***** (SPACE) COMMAND-DISPLAY CURRENT LINE *****
PLNE:          LDY #0          ; PRINT CURRENT LINE
PO2$           LDA (dp:NOWLN),Y
               BEQ PO1$        ; PAST END ?
               CMP #CR         ; DONE?
               BEQ PO1$
               JSR OUTALL      ; PUT IT SOMEWHERE
               STA DIBUFF,Y
               INY
               JMP PO2$

PO1$           STY dp:LENGTH
               STY dp:OLDLEN
PO3:           LDY OUTFLG      ; ONE MORE (CR) FOR TAPE
               CPY #CR
               BEQ PO0$
               JMP CRLF        ; TO OUTPUT DEV

PO0$           JMP CRLF        ; (CR), & DON'T CLR DISPL

; ***** K COMMAND-KILL LINE *****
; DELETE CURRENT LINE
DLNE:          JSR KIFLG       ; CLR K OR I COMM FLG
               NOP
               NOP
               NOP
               JSR PLNE
               JSR ATBOT
               BCS PLNE        ; AT END OF TEXT
               LDY #0
               STY dp:LENGTH
               JSR REPLAC      ; KILL LINE
               JMP PLNE

; ***** I COMMAND-INSERT LINE *****
IN:            JSR INL
               JSR UP          ; DISPLAY NEXT LINE DOWN
               JMP ERRO        ; IF AT BOTTOM PRINT 'END'

INL:           JSR KIFLG       ; CLR K OR I COMM FLG
               LDY #0          ; GET LINE INTO DIBUFF
               STY dp:OLDLEN
               JSR PROMPT
               JSR CLR
;
INO2:          JSR ED_GETC      ; Case-preserving terminal read with echo
               CMP #RUB         ; Backspace ($08)?
               BNE INO2_CHK0$
               CPY #0           ; Already at start of line?
               BEQ INO2         ; Yes -> ignore BS
               DEY              ; Step back in DIBUFF
               JSR BSNEW_BASIC  ; Erase char on terminal ($08, ' ', $08)
               JMP INO2         ; Read next char

INO2_CHK0$:    CMP #0
               BEQ PAT17A$
               JMP INO2A$       ; NEITHER, CONTINUE

PAT17A$        JSR ED_GETC      ; SKIP ON ZEROS
               CMP #RUB         ; UNTIL RUB
               BNE PAT17A$
PAT17B$        JMP INO2         ; GO BACK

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
               JSR CRLF        ; (CR) IF PRI PNTR DIFF FROM 0

INO3A:         JSR PLNE        ; DISPLAY NEXT LINE DOWN
               JSR UPNO        ; PRINT 'END' IF BOTTOM
               JSR DNNO
               JMP ERRO

INO5           JSR REPLAC      ; INSERT HE LINE
               JMP CRLF        ; (CR) IF PRI PTR NOT 0

; ***** R COMMAND-READ LINE *****
; READ TEXT FROM ANY INPUT DEVICE UNTIL
; TWO CONSECUTIVE (CR) ARE ENCOUNTERED
INPU:          JSR WHEREI      ; Prompt IN= (T=SD-Card, CR/Space=Terminal)
               JSR CRLF
INPU1$         JSR INL
               JSR UPNO        ; NEXT LINE
               JMP INPU1$

; ***** L COMMAND-LIST LINES *****
; PRINT FROM HERE N LINES TO ACTIVE OUTPUT DEV
LST:           JSR PSL        ; PRINT '/'
               JSR GCNT        ; GET LINES COUNT
               JSR CRLF
               JSR WHEREO      ; WHERE TO
               JMP LSTO2$      ; ONE MORE LINE

LSTO1$         JSR RCHTTY
               JSR DONE
               BEQ LST3$
LSTO2$         JSR PLNE
               JSR UPNO        ; NEXT LINE
               JSR ATBOT
               BCC LSTO1$      ; NO
LST3$          JSR PO3         ; ONE MORE CRLF FOR TAPE
               JSR DU11        ; CLOSE SD-CARD OUTPUT FILE IF OUTFLG == 'T'
               JMP ENDERR

; ***** F COMMAN-FIND STRING *****
; FIND STRING AND PRINT LINE TO TERMINAL
FCHAR:         JSR FCH
FCHA1:         LDA CURPOS      ; SAVE BUFFER PNTR
               PHA
               JSR CLR         ; CLEAR DISP PNTR
               JSR PLNE
               PLA
               STA CURPOS
               RTS
; FIND A CHARACTER STRING
FCH:           LDY #0
               JSR PROMPT
FC1            JSR READ_RUB       ; GET THE CHARACTER
               CMP #0xD         ; REUSE OLD ARGUMENT??
               BNE FC3
               CPY #0          ; FIRST CHAR?
               BNE FC3
FC2:           JSR UPNO        ; NEXT LINE DOWN
               JMP FC5

FC3            CMP #CR         ; DONE
               BEQ FC4$
               STA STRING,Y    ; no dp addressing for STA ,y
               INY
               CPY #20         ; MAX LENGTH
               BNE FC1
               JMP ERROR

FC4$           JSR CRLF        ; CLEAR DISPLAY
               STY STIY+2      ; COUNT OF CHARACTERS
FC5            LDY #0
               STY CURPOS      ; STRAT AT BEGINNING OF LINENTR IS
FC6$           LDY CURPOS      ; CLOBBER
               LDX #0
FC7$           LDA (dp:NOWLN),Y ; GET THE CHARACTER
               BNE FC8$        ; NOT AT END
               JMP ENDERR

FC8$           CMP #CR         ; END OF LINE
               BEQ FC2
               CMP dp:STRING,X
               BEQ FC9$
               INC CURPOS
               JMP FC6$

FC9$           INY
               INX
               CPX STIY+2      ; DONE?
               BNE FC7$
               RTS

; ***** Q COMMAND-EXIT EDITOR *****
; EXIT THE TEXT EDITOR NEATLY
STOP:          JSR CRLF
               JMP COMIN

; ***** C COMMAND-CHANGE STRING *****
; CHANGE STRING TO ANOTHER STRING IN A LINE
CHNG:          JSR CFLG        ; SET C COMMAND FLG
               JSR FCHAR       ; FIND CORRECT LINE
CHN1$          JSR READ        ; IS (CR) IF OK
               CMP #CR
               BEQ CHN2$
               JSR FC2         ; TRY NEXT ONE
               JSR FCHA1       ; SHOW LINE
               JMP CHN1$

CHN2$          LDA STIY+2      ; GET CHAR COUNT
               STA dp:OLDLEN   ; GET READY FRO REPLAC
               LDA CURPOS      ; PNTR TO BEGINNING OF STRING
               PHA             ; SAVE IT
               JSR ADDA        ; ADD TO NOWLN (LINE PNTR)
               JSR CLR         ; CLEAR DISP
               LDY #M3-EMSG1      ; PRINT 'TO'
               JSR KEP_EDITOR
               LDY #0
               JSR INO2        ; GET NEW STRING & REPLAC
               PLA
               TAX
               BEQ CHN4$
CHN3$          JSR SUB         ; RESTORE NOWLN WHERE IT WAS
               DEX
               BNE CHN3$
CHN4$          JMP PLNE        ; DISPLAY THE CHANGED LINE

; THE FOLLOWING ARE SUBROUTINES USED BY COMMANDS
CFLG:          LDA #1          ; SET FLG FOR C COMMAND
               BNE KI2
KIFLG          LDA #0          ; CLR K OR I COMMAND FLG
KI2            STA COUNT
               RTS

TOPNO:         JSL long:editor_mread_rewind
               LDA dp:TEXT     ; SET CURRENT LINE TO TOP
               LDX dp:TEXT+1
TPO1           STA dp:NOWLN
               STX dp:NOWLN+1
               RTS

SETBOT:        LDA dp:BOTLN    ; SET CURRENT LINE TO BOTTOM
               LDX dp:BOTLN+1
               STA dp:SAVE
               STX dp:SAVE+1
               JMP TPO1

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
               JMP ADDS1A

; MOVE ADDR INTO S1
ADDRS1:        LDA ADDR
               LDX ADDR+1
ADDS1A         STA S1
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
               JSR GOGO

; LENGTH = OLDLEN
R87:           DEY
               CPY #0xFF
               BEQ REP2
R88$           LDA DIBUFF,Y
               STA (dp:NOWLN),Y
               JSR GOGO
               DEY
               BPL R88$
               RTS
R2W            BCS R100        ; LENGTH > OLDLEN

; LENGTH < OLDLEN
               JSR SAVNOW      ; PUT NOWLN INTO ADDR
               JSR ADDRS1      ; PUT IT IN S1 ALSO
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
               JSR LDAY
               STA (dp:NOWLN),Y   ; .... AND MOVE IT UP (DOWN IN ADDR)
               JSR GOGO
               TAX
               LDA S1
               CMP dp:BOTLN       ; DOBE ??
               BNE R5
               LDA S1+1
               CMP dp:BOTLN+1
               BEQ R7
R5             JSR AD1
               INC S1
               BNE R55$
               INC S1+1
R55$           JMP R6

R7:            JSR RESNOW      ; RESTORE NOWLN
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
R11            JMP R8
R87A           JMP R87

; LENGTH > OLDLEN
R100:          LDA dp:LENGTH   ; NEW LINE IS LONGER
               SEC
               SBC dp:OLDLEN
               LDY dp:OLDLEN
               BNE R101$       ; ALREADY HAVE ROOM FOR CR
               ADC #0          ; ADD ONE TO DIFFERENCE
R101$          PHA
               JSR SAVNOW      ; NOWLN ITNO S1
               JSR SETBOT
               LDY #0
R102$          LDA (dp:NOWLN),Y
               CMP #0
               BEQ R108$
               JSR AD1
               JMP R102$

R108$          PLA
               PHA
               CLC
               ADC dp:BOTLN    ; ADD DIFFERENCE TO END
               STA dp:BOTLN    ; STORE NEW END
               BCC R103$
               INC dp:BOTLN+1
R103$          JSR ATEND
               BCC R107$
               LDA dp:SAVE     ; RESTORE OLD BOTTOM
               STA dp:BOTLN
               LDA dp:SAVE+1
               STA dp:BOTLN+1
               JMP ENDERR      ; RAN PAST BUFFER END

R107$          JSR NOWS1       ; SAVE CURRENT END
               PLA
               CLC
               ADC dp:NOWLN
               STA dp:NOWLN
               BCC R104$
               INC dp:NOWLN+1
R104$          LDA #.byte0 S1
               JSR LDAY
               STA (dp:NOWLN),Y
               JSR GOGO
               LDA S1
               CMP ADDR
               BNE R105$
               LDA S1+1
               CMP ADDR+1      ; BACK WHERE WE STARTED ??
               BEQ R106$       ; BRANCH IF DONE
R105$          JSR SUB
               DEC S1
               LDA S1
               CMP #0xFF
               BNE R1051$
               DEC S1+1
R1051$         JMP R104$

R106$          JSR RESNOW
               JMP R9

; SEE IF IT WROTE INTO MEMORY
GOGO:          CMP (dp:NOWLN),Y
               BEQ GOGO1$
; MOVE ADDRESS
               LDA dp:NOWLN
               STA ADDR
               LDA dp:NOWLN+1
               STA ADDR+1
               JMP MEMERR

GOGO1$         RTS             ; OK

; In ENDERR (Editor end-of-buffer / end-of-list):
ENDERR:        JSR DU11        ; Close SD output file if open
               JSR DU13        ; Close SD input file if open
               JSR CLR         ; CLEAR PNTR
               LDY #EMSG2-EMSG1   ; PRINT 'END'
               JSR KEP_EDITOR
               JSR DNNO        ; BACK UP TO LAST LINE
               JSR CRLF
               JMP ERRO

ERROR          JSR LL
               JSR QM
ERRO           JSR CLR
               LDX #0xFF
COM            .equ ERRO
               TXS
               JSR LL          ; I/O TO TERMINAL (KB,D/P OR TTY)
               CLD
               JSR COMM
               JMP COM

; GET EDITOR COMMANDS & DECODE
COMM:          LDX #0
                               ; READ A CHAR WITH '=( )'
               JSR READ        ; READ & ECHO WITH CARROTS
               PHA
               JSR EQUAL
               LDA #'<'
               JSR OUTPUT
               PLA
               PHA
               CMP #CR
               BEQ PATC8C$
               JSR OUTPUT
PATC8C$        LDA #'>'
               JSR OUTPUT
               PLA

ENTRY:         LDX #COMCN1
CD02$          CMP COMTBL,X    ; COMPARE WITH ALL ALLOWABLE COMMANDS
               BEQ CFND1       ; MATCH ,SO PROCESS COMMAND
               DEX
               BPL CD02$
               JSR QM          ; NOT IN LIST ,SO NOT LEGAL COMMAND
               JSR CRLF
               JMP ERRO

CFND1:                         ; (CR) & START DECODING COMMAND
               JSR CRLF        ; DECODE COMMAND
               TXA             ; SAVE INDEX
               ASL A
               TAX
               LDA JTBL,X      ; PART OF ENTRY
               STA S1
               LDA JTBL+1,X
               STA S1+1
               JMP (S1)


; READ FROM MEMORY FOR ASSEMBLER
MREAD:         JSL long:editor_mread_getc
               RTS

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
KEP_EDITOR:    LDA EMSG1,Y     ; Load next character from message table
               PHA             ; Save original byte (with MSB flag)
               AND #0x7F       ; Strip off MSB (data mask)
               JSR OUTPUT      ; Send character to output device
               INY             ; Advance to next character in table
               PLA             ; Retrieve saved original byte
               BPL KEP_EDITOR  ; If MSB was 0, continue loop; else return
               RTS             ; Return when terminator found

COMCN1         .equ 11
; COMMAND TABLE
COMTBL:        .ascii "K RIUDLTBFQC"
JTBL:          .word DLNE,PLNE,INPU,IN,DOWN,UP
               .word LST,TP,BT,FCHAR,STOP,CHNG

;-----------------------------------------------------------------------------
; Text editor messages
;-----------------------------------------------------------------------------
EMSG1:          .ascii "EDITO"
                .byte 0xD2                 ; "EDITOR" ('R' | 0x80)
EMSG2:          .ascii "EN"
                .byte 0xC4                 ; "END" ('D' | 0x80)
M3:             .ascii "TO"
                .byte EQS                  ; "TO=" prompt
