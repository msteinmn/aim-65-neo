       *=$A000
UDRB   *=*+1
UDRAH  *=*+1
UDDRB  *=*+1
UDDRA  *=*+1
UT1L   *=*+1
UT1CH  *=*+1
UT1LL  *=*+1
UT1LH  *=*+1
UT2L   *=*+1
UT2CH  *=*+1
USR    *=*+1
UACR   *=*+1
UPCR   *=*+1
UIFR   *=*+1
UIER   *=*+1
UDRA   *=*+1
ASSEM  =$D000
BASIEN =$B000
BASIRE =$B003
       *=$00DF
NOWLN  *=*+2
BOTLN  *=*+2
TEXT   *=*+2
END    *=*+2
SAVE   *=*+2
OLDLEN *=*+1
LENGTH *=*+1
STRING *=*+20
       *=$0100
BKS    *=*+8
UIN    *=*+2
UOUT   *=*+2
KEYF1  *=*+3
KEYF2  *=*+3
KEYF3  *=*+3
       *=$0116
FORMA  *=*+1
LMNEM  *=*+1
RMNEM  *=*+14
MOVAD  *=*+8
TYPE   *=*+2
TMASK1 =MOVAD
TMASK2 =MOVAD+1
CH     *=*+3
ADFLD  *=*+20
HISTM  =$A42E
BYTESM =HISTM+1
TEMPX  =HISTM+3
TEMPA  =HISTM+5
OPCODE =HISTM+6
CODFLG =HISTM+9
       *=$A400
MONRAM *=*+0
IRQV4  *=*+2
NMIV2  *=*+2
IRQV2  *=*+2
DILINK *=*+2
TSPEED *=*+1
GAP    *=*+1
NPUL   *=*+1
TIMG   *=*+3
REGF   *=*+1
DISFLG *=*+1
BKFLG  *=*+1
PRIFLG *=*+1
INFLG  *=*+1
OUTFLG *=*+1
HISTP  *=*+1
CURPO2 *=*+1
CURPOS *=*+1
CNTH30 *=*+1
CNTL30 *=*+1
COUNT  *=*+1
S1     *=*+2
ADDR   *=*+2
CKSUM  *=*+2
S2     =BKS+6
SAVPS  *=*+1
SAVA   *=*+1
SAVX   *=*+1
SAVY   *=*+1
SAVS   *=*+1
SAVPC  *=*+2
STIY   *=*+3
CPIY   *=*+3
       *=*+1
LDIY   =CPIY
NAME   *=*+6
TAPIN  *=*+1
TAPOUT *=*+1
TAPTR  *=*+1
TAPTR2 *=*+1
HIST   =NAME
BLK    =$0115
TABUFF =$0116
BLKO   =$0168
TABUF2 =$00AD
DIBUFF *=*+40
IBUFM  *=*+20
IDIR   *=*+1
ICOL   *=*+1
IOFFST *=*+1
IDOT   *=*+1
IOUTL  *=*+1
IOUTU  *=*+1
IBITL  *=*+1
IBITU  *=*+1
IMASK  *=*+1
JUMP   *=*+2
ROLLFL *=*+1
KMASK  =CPIY
STBKEY =CPIY+1
       *=$A480
DRA2   *=*+1
DDRA2  *=*+1
DRB2   *=*+1
DDRB2  *=*+1
       *=$A484
DNPA7  *=*+1
DPPA7  *=*+1
ENPA7  *=*+1
EPPA7  *=*+1
       *=$A485
RINT   *=*+1
       *=$A494
DIV1   *=*+1
DIVB   *=*+1
DIV64  *=*+1
DI1024 *=*+1
       *=$A800
DRB    *=*+1
DRAH   *=*+1
DDRB   *=*+1
DDRA   *=*+1
T1L    *=*+1
T1CH   *=*+1
T1LL   *=*+1
T1LH   *=*+1
T2L    *=*+1
T2H    *=*+1
SR     *=*+1
ACR    *=*+1
PCR    *=*+1
IFR    *=*+1
IER    *=*+1
DRA    *=*+1
DATIN  =$0E
DATOUT =$0C
PRST   =$00
SP12   =$01
MON    =$C0
MOFF   =$E0
MPRST  =$10
MSP12  =$02
MT2    =$20
PRTIME =1700
DEBTIM =5000
T2I    =$00
T1I    =$00
T1FR   =$C0
       *=$AC00
RA     *=*+1
CRA    *=*+1
RB     *=*+1
CRB    *=*+1
NULLC  =$FF
CR     =$0D
LF     =$0A
ESCAPE =$1B
RUB    =$08
EQS    =$BD
       *=$E000
M1     .BYT 'FROM',EQS
M3     .BYT 'TO',EQS
M4     .BYT ' **** PS AA XX YY S',$D3
M5     .BYT 'MORE',$BF
M6     .BYT 'ON',$A0
M7     .BYT 'OF',$C6
M8     .BYT 'BR',$CB
M9     .BYT 'IN',EQS
M10    .BYT 'OUT',EQS
M11    .BYT ' MEM FAIL',$A0
M12    .BYT ' PRINTER DOW',$CE
TMSG0  .BYT ' SRCH'
TMSG1  .BYT ' F',EQS
TMSG2  .BYT 'T',EQS
TMSG3  .BYT $A0,$C5,$D2,$D2
       .BYT $CF,$D2,$A0,$A0,$A0,$A0,$A0,$A0,';'
TMSG5  .BYT 'A',EQS
TMSG6  .BYT 'BLK=',$A0
TMSG7  .BYT $A0,$CC,$CF,$C1,$C4,';'
EMSG1  .BYT 'EDITO',$D2
EMSG2  .BYT 'EN',$C4
NMIV1  JMP (NMIV2)
IRQV1  JMP (IRQV2)
NMIV3  STA SAVA
       PLA
       STA SAVPS
       CLD
       STX SAVX
       STY SAVY
       PLA
       STA SAVPC
       PLA
       STA SAVPC+1
       TSX
       STX SAVS
       LDY HISTP
       LDA SAVPC+1
       STA HIST,Y
       LDA SAVPC
       STA HIST+1,Y
       JSR NHIS
       LDA BKFLG
       BEQ NMI5
       JSR CKB
       BCC NMI5
NMI4   JMP IRQ2
NMI5   JSR DONE
       BEQ NMI4
       JSR RCHEK
       JMP GOBK
RSET   CLD
       SEI
       LDX #$FF
       TXS
       STX SAVS
       LDX #14
RS1    LDA INTAB1,X
       STA DRB,X
       DEX
       BPL RS1
       LDX #3
RS2    LDA INTAB2,X
       STA DRA2,X
       DEX
       BPL RS2
       LDA INTAB3
       CMP NMIV2
       BNE RS3A
       LDA INTAB3+1
       CMP NMIV2+1
       BNE RS3A
       LDX #16
       BNE RS3
RS3A   LDX #0
RS3    LDA INTAB3,X
       STA NMIV2,X
       INX
       CPX #21
       BCC RS3
       LDA #0
       LDX #1
       JSR SETREG
       LDA #$FF
       DEX
       JSR SETREG
       LDA #$04
       INX
       JSR SETREG
       BNE RS3B
SETREG STA RA,X
       STA RB,X
       RTS
RS3B   CLI
       LDA #$08
RS4    BIT DRB
       BNE RS7
       BVS RS4
       LDA #$FF
       STA T2H
RS5    BIT DRB
       BVC RS5
       LDA T2H
       EOR #$FF
       STA CNTH30
       LDA T2L
       EOR #$FF
       JSR PATCH1
RS6    JSR CRLOW
       JMP PAT21
RS7    LDX #19
RS8    TXA
       PHA
       LDA #0
       JSR OUTDD1
       PLA
       TAX
       DEX
       BPL RS8
       BMI RS6
IRQV3  STA SAVA
       PLA
       PHA
       AND #$10
       BNE IRQ1
       LDA SAVA
       JMP (IRQV4)
IRQ1   PLA
       STA SAVPS
       STX SAVX
       STY SAVY
       CLD
       PLA
       SEC
       SBC #1
       STA SAVPC
       PLA
       SBC #0
       STA SAVPC+1
       TSX
       STX SAVS
IRQ2   JSR REGQ
START  JMP PAT19
STA1   LDA #$BC
       JSR OUTPUT
       JSR RED1
       PHA
       LDA #'>
       JSR OUTPUT
       PLA
       LDX #MCNT
MCM2   CMP COMB,X
       BEQ MCM3
       DEX
       BPL MCM2
       JSR QM
COMIN  CLD
       JSR LL
       LDX SAVS
       TXS
       JMP START
MCM3   TXA
       ASL A
       TAX
       LDA MONCOM,X
       STA JUMP
       LDA MONCOM+1,X
       STA JUMP+1
       JSR JMPR
       JMP START
JMPR   JMP (JUMP)
MCNT   =    32
COMB   .BYT 'ETRMG/LDN*AXYPS '
       .BYT 'B?#HVZIK123456[]',$5E
MONCOM .WOR EDIT,REENTR,REG,MEM,GO
       .WOR CHNGG,LOAD,DUMP,ASSEM,CGPC,CGA
       .WOR CGX,CGY,CGPS,CGS,NXT5,BRKA
       .WOR SHOW,CLRBK,SHIS,REGT,TRACE
       .WOR MNEENT,KDISA,TOGTA1,TOGTA2,VECKSM
       .WORD BRKK,BASIEN,BASIRE
       .WOR KEYF1,KEYF2,KEYF3
REG    JSR CRLOW
       LDY #M4-M1
       JSR KEP
       JSR CRCK
REG1   JSR BLANK
       LDY #SAVPC-ADDR
       JSR WRITAD
       LDA #<SAVPS
       STA ADDR
       LDA #>SAVPS
       STA ADDR+1
       LDX #5
       BNE MEM1
MEM    JSR ADDIN
       BCS MEM3
MEIN   LDX #4
MEM1   LDY #0
MEM2   JSR BLANK
       LDA #<ADDR
       JSR LDAY
       JSR NUMA
       INY
       DEX
       BNE MEM2
MEM3   RTS
GO     JSR PSL1
       JSR GCNT
       JSR CRLF
       JMP GOBK1
GOBK   LDA REGF
       BEQ GOBK0
       JSR REG1
       JSR CRCK
GOBK0  JSR RCHEK
       LDA DISFLG
       BEQ GOBK1
       JSR DISASM
       JSR CRLOW
GOBK1  LDX SAVS
       TXS
       LDY SAVY
       LDX SAVX
       LDA SAVPC+1
       PHA
       LDA SAVPC
       PHA
       LDA SAVPS
       PHA
       LDA SAVA
       RTI
CHNGG  JSR BLANK
       JSR WRITAZ
CHNG1  JSR BLANK
       JSR RD2
       BCC CH2
       CMP #$20
       BNE CH3
       JSR BLANK
       JMP CH4
CH2    JSR SADDR
       BEQ CH4
       JMP MEMERR
CH4    INY
       CPY #4
       BNE CHNG1
CH3    JSR NXTADD
       LDA #CR
       JMP PATC10
NXTADD TYA
       CLC
       ADC ADDR
       STA ADDR
       BCC NXTA1
       INC ADDR+1
NXTA1  RTS
WRITAZ LDY #0
WRITAD LDA ADDR+1,Y
       LDX ADDR,Y
       JMP WRAX
LOAD   JSR WHEREI
LOAD1  JSR INALL
       CMP #';
       BNE LOAD1
       JSR CLRCK
       JSR CHEKAR
       TAX
       JSR CHEKAR
       STA ADDR+1
       JSR CHEKAR
       STA ADDR
       TXA
       BEQ LOAD4
LOAD2  JSR RBYTE
       JSR STBYTE
       DEX
       BNE LOAD2
       JSR RBYTE
       CMP CKSUM+1
       BNE CKERR
       JSR RBYTE
       CMP CKSUM
       BNE CKERR
       BEQ LOAD1
LOAD4  LDX #5
LOAD5  JSR RBYTE
       DEX
       BNE LOAD5
       JSR INALL
       JMP DU13
LOADTA LDA #$00
       STA BLK
       JSR TIBY1
       DEX
       STX CURPO2
       LDA TABUFF,X
       BNE LOADTA
       INX
       INC PRIFLG
       LDY #TMSG0-M1
       JSR KEP
LOAD1A LDA TABUFF,X
       JSR OUTPUT
       INX
       CPX #6
       BNE LOAD1A
       JSR BLANK
       LDY #TMSG6-M1
       JSR KEP
       DEC PRIFLG
       JSR ADDBK1
       LDX #1
LOADT2 LDA TABUFF,X
       CMP NAME-1,X
       BNE LOADTA
       INX
       CPX #6
       BNE LOADT2
       STX TAPTR
       INC PRIFLG
       LDA #0
       STA CURPO2
       LDY #TMSG7-M1
       JSR CKER1
       DEC PRIFLG
       RTS
CKERR  JSR CKERO
       JSR WRITAZ
       JMP COMIN
CKERO  JSR LL
       JSR CRCK
CKERO0 LDY #TMSG3-M1
CKER1  LDA M1,Y
       CMP #';
       BEQ CKER2
       JSR OUTPUT
       INY
       BNE CKER1
CKER2  RTS
LOADKI JSR CLRCK
LOADK1 JSR TAISET
LOADK2 JSR GETTAP
       CMP #'*
       BEQ LOADK3
       CMP #$16
       BNE LOADK1
       BEQ LOADK2
LOADK3 JSR RBYTE
       STA SAVA
       JSR CHEKAR
       STA ADDR
       JSR CHEKAR
       STA ADDR+1
       JSR GETID
       CMP SAVA
       BNE LOADKI
LOADK5 LDX #$02
LOADK6 JSR GETTAP
       CMP #'/
       BEQ LOADK7
       JSR PACK
       BCS CKERR
       DEX
       BNE LOADK6
       JSR STBYTE
       JMP LOADK5
LOADK7 JSR RBYTE
       CMP CKSUM
       BNE CKERR
       JSR RBYTE
       CMP CKSUM+1
       BNE CKERR
       PLA
       PLA
       JMP DU13
RBYTE  LDA INFLG
       CMP #'T
       BNE RBYT1
       JMP INALL
RBYT1  JSR INALL
       JSR PACK
       JSR INALL
       JMP PACK
STBYTE JSR CHEKA
       LDY #0
       JSR SADDR
       BEQ *+5
       JMP MEMERR
       LDY #1
       JMP NXTADD
GETID  LDX #4
GID1   LDA NAME,X
       DEX
       CMP #$20
       BEQ GID1
       LDA NAME,X
       JSR PACK
       LDA NAME+1,X
       JMP PACK
DUMP   LDA BKFLG
       PHA
       LDA #00
       STA BKFLG
DU1    JSR CRCK
DU0    JSR FROM
       BCS DU0
       JSR BLANK
       JSR ADDRS1
DU1B   JSR TO
       BCS DU1B
       JSR CRLOW
       LDA BKFLG
       BNE DV1A
       JSR WHEREO
       LDA #0
       STA S2
       STA S2+1
       INC BKFLG
DV1A   LDA OUTFLG
       CMP #'K
       BNE *+6
       PLA
       JMP DUMPKI
       LDY #1
       JSR NXTADD
DU2    JSR CRLF
       JSR RCHEK
       JSR CLRCK
       LDA ADDR
       SEC
       SBC S1
       PHA
       LDA ADDR+1
       SBC S1+1
       BNE DU6
       PLA
       BEQ DU10
       CMP #24
       BCC DU8
       BCS DU7
DU6    PLA
DU7    LDA #24
DU8    PHA
       JSR SEMI
       PLA
       STA COUNT
       JSR OUTCK
       LDA S1+1
       JSR OUTCK
       LDA S1
       JSR OUTCK
DU9    JSR OUTCKS
       LDA #0
       STA CURPO2
       JSR ADDS1
       DEC COUNT
       BNE DU9
       LDA CKSUM+1
       JSR OUTCK1
       LDA CKSUM
       JSR OUTCK1
       JSR INCS2
       JMP DU2
DU10   LDY #M5-M1
       JSR KEPR
       CMP #'Y
       BNE *+5
       JMP DU1
       PLA
       STA BKFLG
       JSR INCS2
       JSR SEMI
       LDX #2
       LDA #0
       JSR OUTCK1
DU10A  LDA S2+1
       JSR OUTCK1
       LDA S2
       JSR OUTCK1
       DEX
       BNE DU10A
       JSR CRLF
DU11   LDA OUTFLG
       CMP #'T
       BNE DU13
DU12   LDA TAPTR2
       CMP #1
       BEQ DU13
       LDA #0
       JSR TOBYTE
       JMP DU12
DU13   JSR CRLOW
       CLC
       LDA #T1I
       STA ACR
DU14   LDA #$34
       STA DRB
       JMP LL
OUTCKS LDA #<S1
       LDY #0
       JSR LDAY
OUTCK  JSR CHEKA
OUTCK1 PHA
       LDA OUTFLG
       CMP #'T
       BNE OUTCK2
       PLA
       JMP TOBYTE
OUTCK2 PLA
       JMP NUMA
CHEKAR JSR RBYTE
CHEKA  PHA
       CLC
       ADC CKSUM
       STA CKSUM
       BCC *+5
       INC CKSUM+1
       PLA
       RTS
ADDS1  INC S1
       BNE ADD1
       INC S1+1
ADD1   RTS
INCS2  INC S2
       BNE *+5
       INC S2+1
       RTS
DUMPTA LDX #0
       TXA
       STX BLKO
       STX TAPTR2
       JSR TOBYTE
DUMPT1 LDA NAME,X
       JSR TOBYTE
       INX
       CPX #5
       BNE DUMPT1
       RTS
DUMPKI JSR TAOSET
       LDA #'*
       JSR OUTTAP
       JSR GETID
       JSR OUTCK1
       JSR CLRCK
       LDA S1
       JSR OUTCK
       LDA S1+1
       JSR OUTCK
DUK2   JSR OUTCKS
       JSR ADDS1
       LDA S1
       CMP ADDR
       LDA S1+1
       SBC ADDR+1
       BCC DUK2
       LDA #$2F
       JSR OUTTAP
       LDA CKSUM
       JSR NUMA
       LDA CKSUM+1
       JSR NUMA
       LDA #$04
       JSR OUTTAP
       JSR OUTTAP
       JMP DU13
CGPC   JSR ADDIN
CGPC0  JSR CGPC1
       JMP CRLOW
CGPC1  LDA ADDR+1
       STA SAVPC+1
       LDA ADDR
       STA SAVPC
       RTS
CGPS   LDX #0
       BEQ CGALL
CGA    LDX #1
       BNE CGALL
CGX    LDX #2
       BNE CGALL
CGY    LDX #3
       BNE CGALL
CGS    LDX #4
CGALL  JSR EQUAL
       JSR RD2
       BCS GOERR
       STA SAVPS,X
       RTS
GOERR  JSR QM
       BNE CGALL
NXT5   JSR BLANK
       LDY #4
       JSR NXTADD
       JSR WRITAZ
       JMP MEIN
BRKA   LDY #M8-M1
       JSR KEP
BRK1   JSR PSL1
       JSR REDOUT
       SEC
       SBC #$30
       BMI BKERR
       CMP #4
       BMI BKOK
BKERR  JSR QM
       BNE BRK1
BKOK   ASL A
       PHA
       JSR ADDIN
       PLA
       BCS BK02
       JSR PATC18
       TAX
       LDA ADDR
       STA BKS,X
       LDA ADDR+1
       STA BKS+1,X
BK02   RTS
SHOW   LDY #0
       JSR CRLOW
SH1    JSR BLANK
       LDX BKS,Y
       LDA BKS+1,Y
       JSR WRAX
       INY
       INY
       CPY #8
       BNE SH1
       RTS
SHIS   LDX #5
       STX STIY+2
SHI1   LDY HISTP
       JSR CRLOW
       JSR BLANK
       LDA HIST,Y
       JSR NUMA
       LDA HIST+1,Y
       JSR NUMA
       JSR NHIS
       DEC STIY+2
       BNE SHI1
       RTS
NHIS   INY
       INY
       CPY #10
       BNE NH1
       LDY #0
NH1    STY HISTP
       RTS
VECKSM JSR WHEREI
       JSR INALL
       CMP #CR
       BNE VECK2
VECK1  JSR INALL
       CMP #';
       BNE VECK1
       JSR INALL
       JMP PAT20
       NOP
VECK2  JSR INALL
       CMP #CR
       BNE VECK2
       JSR INALL
       CMP #CR
       BNE VECK2
       JMP DU13
TOGTA1 LDA DRB
       EOR #$10
       STA DRB
       AND #$10
       BEQ BRK3
       BNE BRK4
TOGTA2 LDA DRB
       EOR #$20
       STA DRB
       AND #$20
       BEQ BRK3
       BNE BRK4
REGT   LDX #<REGF
       BNE TOGL
TRACE  LDX #<DISFLG
       BNE TOGL
PRITR  LDX #<PRIFLG
       BNE TOGL
BRKK   LDX #<BKFLG
TOGL   LDA MONRAM,X
       BEQ TOGL1
       LDA #0
       STA MONRAM,X
BRK3   LDY #M7-M1
BRK2   JMP KEP
TOGL1  SEC
       ROR MONRAM,X
BRK4   LDY #M6-M1
       BNE BRK2
CLRBK  LDA #0
       LDX #7
RS20   STA BKS,X
       DEX
       BPL RS20
       BMI BRK3
KDISA  LDA #'*
       JSR OUTPUT
       JSR ADDIN
       BCS KDISA
       JSR CGPC0
       JSR PSL1
       JSR GCNT
       JSR CRCK
       JMP JD2
JD1    JSR RCHEK
       JSR DONE
       BEQ JD4
JD2    JSR DISASM
       LDA SAVPC
       SEC
       ADC LENGTH
       STA SAVPC
       BCC JD3
       INC SAVPC+1
JD3    JSR CRCK
       JMP JD1
JD4    RTS
INTAB1 .BYT $34,$00,$37,$FF,$25,$FF,$25,$FF
       .BYT $FF,$FF,$00,T1I+T2I
       .BYT MOFF+PRST+SP12,$FF,$7F
INTAB2 .BYT $FF,$FF,$00,$00
INTAB3 .WORD NMIV3,IRQV3,OUTDIS
       .BYT $C7,$08,$02,$CA,$03,$80,$00,$00
       .BYT $00,$80,$0D,$0D,$00,$00,$00
CKB    LDX #7
CKB2   LDA BKS,X
       DEX
       CMP SAVPC+1
       BNE CKB1
       LDA BKS,X
       CMP SAVPC
       BNE CKB1
       SEC
       RTS
CKB1   DEX
       BPL CKB2
       CLC
       RTS
GCNT   JSR RD2
       BCC GCN1
       EOR #$0C
GCN1   STA COUNT
       RTS
DONE   LDA COUNT
       CMP #$2C
       BEQ DON1
       SED
       SEC
       SBC #1
       CLD
       STA COUNT
       RTS
DON1   LDA #$2C
       RTS
FROM   LDY #0
       BEQ TO1
TO     LDY #M3-M1
TO1    JSR KEP
       JMP ADDNE
KEP    LDA M1,Y
       PHA
       AND #$7F
       JSR OUTPUT
       INY
       PLA
       BPL KEP
       RTS
PROMPT LDA INFLG
       CMP #'T
       JMP PATC11
PROMP1 JSR TTYTST
       BNE PR2
       LDA #'*
PR1    JMP OUTPUT
PR2    LDA #CR
       JMP OUTDIS
QM     LDA #'?
       BNE PR1
EQUAL  LDA #'=
       BNE PR1
PSLS   JSR TTYTST
       BEQ PSL1
       JSR PHXY
       DEC CURPO2
       LDX CURPO2
       CPX #20
       BCS PSL0
       LDA #$20
       JSR OUTDP1
       DEC CURPO2
       JMP PSLO0
       NOP
       NOP
PSL0   JSR PATC12
       DEX
       JSR OUTD2A
PSLO0  LDA CURPO2
       CMP #21
       BCC PSLOB
       CMP #41
       BCC PSLOA
       LDY #40
       SBC #40
       JMP PSLOC
PSLOA  LDY #20
       SEC
       SBC #20
       JMP PSLOC
PSLOB  LDY #0
PSLOC  STA CURPOS
       LDX #0
PSLOD  LDA DIBUFF,Y
       STA IBUFM,X
       INX
       INY
       CPX CURPOS
       BCC PSLOD
       JSR OUTPR
       JSR PLXY
       RTS
PSL1   LDA #'/
       BNE PR1
BLANK2 JSR BLANK
BLANK  LDA #' '
       BNE PR1
TTYTST LDA #$08
       BIT DRB
       RTS
WHEREI LDY #M9-M1
       JSR KEPR
       STA INFLG
       CMP #'T
       BNE WHE1
       LDX #0
       JSR FNAM
       JMP LOADTA
WHE1   CMP #'K
       BNE WHE2
       LDX #0
       JSR FNAM
       JMP LOADKI
WHE2   CMP #'U
       BNE WHE3
       CLC
       JMP (UIN)
WHE3   RTS
WHEREO LDY #M10-M1
       JSR KEPR
       STA OUTFLG
       CMP #'T
       BNE WHRO1
       LDX #1
       JSR FNAM
       JMP DUMPTA
WHRO1  CMP #'K
       BNE WHRO2
       LDX #1
       JMP FNAM
WHRO2  CMP #'P
       BNE WHRO3
       LDA #CR
       JMP OUTPRI
WHRO3  CMP #'U
       BNE WHRO4
       CLC
       JMP (UOUT)
WHRO4  JMP CRLOW
FNAM   JSR PHXY
       JSR NAMO
WHICHT LDY #TMSG2-M1
       JSR KEPR
       CMP #CR
       BNE TAP1
       LDA #$31
TAP1   SEC
       SBC #$31
       BMI TAP2
       CMP #2
       BMI TAP3
TAP2   JSR QM
       JMP WHICHT
TAP3   JSR PLXY
       STA TAPIN,X
       JSR CUREAD
       JSR CRCK
       RTS
NAMO   LDY #TMSG1-M1
       JSR KEP
       LDY #0
NAMO1  JSR RDRUB
       CMP #CR
       BEQ NAMO2
       CMP #$20
       BEQ NAMO2
       STA NAME,Y
       INY
       CPY #5
       BNE NAMO1
NAMO2  LDA #$20
NAMO3  CPY #5
       BEQ NAMO4
       STA NAME,Y
       INY
       BNE NAMO3
NAMO4  JMP BLANK
INLOW  LDA #CR
       STA INFLG
       RTS
LL     JSR INLOW
OUTLOW LDA #CR
       STA OUTFLG
OUTL1  RTS
RCHEK  JSR TTYTST
       BEQ RCHTTY
       JSR ROONEK
       DEY
       BMI RCH3
       LDX #0
       JSR GETK2
       CMP #ESCAPE
       BEQ REA1
       CMP #$20
       BNE RCH3
RCH2   JSR ROONEK
       DEY
       BMI RCH2
RCH3   RTS
RCHTTY BVS RCHT1
RCHT2  BIT DRB
       BVC RCHT2
       JSR DELAY
       JSR GETTTY
       CMP #ESCAPE
       BEQ REA1
       CMP #$20
       BNE RCHT2
RCHT1  RTS
READ   JSR PHXY
       JSR TTYTST
       BNE READ1
       JSR GETTTY
       JMP READ2
READ1  JSR GETKEY
READ2  JSR PLXY
       AND #$7F
       CMP #ESCAPE
       BNE RCHT1
REA1   JSR PATC18
       JMP COMIN
RB2    JSR PSLS
RDRUB  JSR CUREAD
       CMP #RUB
       BEQ RDR1
       CMP #$7F
       BNE RED2
RDR1   DEY
       BPL RB2
       INY
       BEQ RDRUB
KEPR   JSR KEP
REDOUT JSR CUREAD
RED2   CMP #CR
       BEQ RCHT1
OUTPUT PHA
OUT1   LDA PRIFLG
       AND #$01
       BEQ OUT1A
       PLA
       JMP OUTDP1
OUT1A  JSR TTYTST
       BNE OUT2
       PLA
       JMP OUTTTY
OUT2   PLA
       JMP OUTDP
INALL  LDA INFLG
       CMP #'T
       BNE *+5
       JMP TIBYTE
       CMP #'K
       BNE *+5
       JMP GETTAP
       CMP #'M
       BNE *+5
       JMP MREAD
       CMP #'U
       BNE *+6
       SEC
       JMP (UIN)
       CMP #'L
       BNE RDRUB
       JMP GETTTY
SEMI   LDA #';
OUTALL PHA
       LDA OUTFLG
       CMP #'T
       BNE OUTA1
       PLA
       JMP TOBYTE
OUTA1  CMP #'K
       BNE OUTA2
       PLA
       JMP OUTTAP
OUTA2  CMP #'P
       BNE OUTA3
       SEC
       ROR PRIFLG
       PLA
       PHP
       JSR OUTPRI
       PLP
       ROL PRIFLG
       RTS
OUTA3  CMP #'U
       BNE OUTA4
       SEC
       JMP (UOUT)
OUTA4  CMP #'X
       BNE OUT1
       PLA
       RTS
CRLF   LDA #CR
       JSR OUTALL
       JSR TTYTST
       BNE CR2J
       LDA OUTFLG
       CMP #'T
       BEQ CR2J
       CMP #'K
       BEQ CR2J
       CMP #'P
       BEQ CR2J
       LDA #LF
       JSR OUTALL
       LDA #NULLC
       JMP OUTALL
CRLOW  PHA
       LDA OUTFLG
       PHA
       JSR OUTLOW
       JSR CRLF
       PLA
       STA OUTFLG
       PLA
CR2J   RTS
CRCK   LDA INFLG
       CMP #'L
       BNE CRCK1
       RTS
CRCK1  JSR TTYTST
       BEQ CRLOW
       LDA CURPOS
       BEQ CRCK2
       LDA #CR
       JSR OUTPRI
CRCK2  LDA #$8D
       JMP OUTDP1
       NOP
       NOP
WRAX   JSR NUMA
       TXA
NUMA   PHA
       LSR A
       LSR A
       LSR A
       LSR A
       JSR NOUT
       PLA
       AND #$F
NOUT   CLC
       ADC #$30
       CMP #$3A
       BCC LT10
       ADC #6
LT10   JMP OUTALL
RD2    JSR REDOUT
       CMP #$D
       BEQ RSPAC
       CMP #$20
       BEQ RSPAC
       CMP #'.
       BNE RD1
       LDA #$20
       BNE RSPAC
RD1    JSR PACK
       BCS RSPAC
       JSR REDOUT
       JMP PACK
RSPAC  SEC
       RTS
HEX    PHA
       LDA #0
       STA STIY+2
       PLA
PACK   CMP #$30
       BCC RSPAC
       CMP #$47
       BCS RSPAC
       CMP #$3A
       BCC PAK1
       CMP #$40
       BCC RSPAC
       ADC #8
PAK1   ROL A
       ROL A
       ROL A
       ROL A
       STX CPIY+3
       LDX #4
PAK2   ROL A
       ROL STIY+2
       DEX
       BNE PAK2
       LDX CPIY+3
       LDA STIY+2
       CLC
       RTS
ADDIN  JSR EQUAL
ADDNE  LDA CURPO2
       PHA
       LDY #0
ADDN1  JSR RDRUB
       CMP #CR
       BEQ ADDN2
       CMP #$20
       BEQ ADDN2
       INY
       CPY #11
       BCC ADDN1
ADDN2  PLA
       STA CPIY+3
       CPY #0
       BNE ADDN3
       LDA #$02
       STA ADDR+1
       STA CKSUM
       STY ADDR
       CLC
       RTS
ADDN3  LDX #0
       DEY
       DEY
       DEY
       DEY
       BPL ADDN5
       TYA
       EOR #$FF
       TAY
ADDN4  LDA #$30
       STA ADDR,X
       INX
       DEY
       BPL ADDN4
       LDY CPIY+3
       JMP ADDN6
ADDN5  TYA
       CLC
       ADC CPIY+3
       TAY
ADDN6  LDA DIBUFF,Y
       STA ADDR,X
       INY
       INX
       CPX #4
       BNE ADDN6
       LDX #1
       LDY #0
ADDN7  LDA ADDR,Y
       JSR HEX
       BCS ADDN8
       INY
       LDA ADDR,Y
       INY
       JSR PACK
       BCS ADDN8
       STA ADDR,X
       DEX
       BPL ADDN7
       INX
       STX CKSUM
       CLC
       RTS
ADDN8  JSR CKERO0
       JSR CRCK
       SEC
       RTS
MEMERR JSR CRCK
       JSR NXTADD
       LDY #M11-M1
       JSR KEP
       JSR WRITAZ
       JMP COMIN
CLR    LDA #0
       STA CURPO2
       STA CURPOS
       RTS
CLRCK  LDA #0
       STA CKSUM+1
       STA CKSUM
       RTS
PCLLD  LDA #<SAVPC
LDAY   STY CPIY+3
       TAY
       LDA MONRAM,Y
       STA LDIY+1
       LDA MONRAM+1,Y
       STA LDIY+2
       LDY CPIY+3
       LDA #$B9
       STA LDIY
       LDA #$60
       STA LDIY+3
       JMP LDIY
SADDR  PHA
       LDA ADDR
       STA STIY+1
       STA CPIY+1
       LDA ADDR+1
       STA STIY+2
       STA CPIY+2
       LDA #$99
       STA STIY
       LDA #$D9
       STA CPIY
       LDA #$60
       STA CPIY+3
       PLA
       JMP STIY
PHXY STA CPIY+3
       TYA
       PHA
       TXA
       PHA
       JSR SWSTAK
       LDA CPIY+3
       RTS
PLXY   STA CPIY+3
       JSR SWSTAK
       PLA
       TAX
       PLA
       TAY
       LDA CPIY+3
       RTS
SWSTAK TSX
       LDA #2
SWST1  PHA
       LDA $0106,X
       LDY $0104,X
       STA $0104,X
       TYA
       STA $0106,X
       DEX
       PLA
       SEC
       SBC #1
       BNE SWST1
       LDA $0108,X
       TAY
       LDA $0107,X
       TAX
       RTS
GETTTY TXA
       PHA
       LDX #$07
       STX CPIY
GET1   BIT DRB
       BVS GET1
       JSR DELAY
       JSR DEHALF
GET3   LDA DRB
       AND #$40
       LSR CPIY
       ORA CPIY
       STA CPIY
       JSR DELAY
       DEX
       BNE GET3
       JSR DELAY
       JSR DEHALF
       PLA
       TAX
       LDA CPIY
       AND #$7F
       RTS
DELAY  LDA CNTL30
       STA T2L
       LDA CNTH30
DE1    STA T2H
DE2    LDA IFR
       AND #MT2
       BEQ DE2
       RTS
DEHALF LDA CNTH30
       LSR A
       LDA CNTL30
       ROR A
       STA T2L
       LDA CNTH30
       LSR A
       STA T2H
       JMP DE2
GETKDO LDA #0
       STA IDOT
       JSR IPO0
GETKEY JSR ROONEK
GETKY  JSR DEBKEY
       LDA #$8F
       STA DRA2
       LDA DRB2
       LSR A
       BCS GETK1
       LDX #3
       LDA #$7F
GETKO  SEC
       ROR A
       PHA
       JSR ONEK2
       LDA DRB2
       LSR A
       BCC GETKOO
       PLA
       DEX
       BNE GETKO
       BEQ GETKY
GETKOO PLA
       LDA STBKEY
       EOR #$FF
       TAX
       INC KMASK
GETK1  JSR ONEKEY
       DEY
       BNE GETK1B
       LDA STBKEY
       CMP #$F7
       BCS GETK2
       BCC GETKY
GETK1B BMI GETKY
GETK2  JSR DEBK1
       TYA
       ASL A
       ASL A
       ASL A
       TAY
       LDA STBKEY
GETK3  LSR A
       BCC GETK4
       INY
       BNE GETK3
GETK4  LDA ROW1,Y
       PHA
       TXA
       BEQ GETK7
       AND #$10
       BEQ GETK5
       PLA
       AND #$3F
       JMP GETK8
GETK5  PLA
       PHA
       AND #$40
       BNE GETK7
       PLA
       PHA
       AND #$0F
       BEQ GETK7
       CMP #$0C
       BCS GETK6
       PLA
       AND #$EF
       BNE GETK8
GETK6  PLA
       ORA #$10
       BNE GETK8
GETK7  PLA
GETK8  CMP #$60
       BNE GETK11
       CPX #0
       BEQ GETK10
       AND #$4F
GETK11 CMP #$1C
       BNE GETK13
       JSR PRITR
       LDY #1
GETK12 LDA CURPO2,Y
       SEC
       SBC #3
       STA CURPO2,Y
       DEY
       BPL GETK12
       JMP GETKEY
GETK13 CMP #'\
       BNE GETK14
       JSR IPSO
       JMP GETKEY
GETK14 RTS
GETK10 JMP GETKDO
ROONEK LDA DRB2
       CMP #$FF
       BEQ R001
       ORA ROLLFL
       EOR #$FF
       BNE ROONEK
       JSR DEBKEY
R001   LDA #0
       STA KMASK
ONEKEY LDA #$7F
       BNE ONEK2
ONEK1  SEC
       ROR A
ONEK2  STA DRA2
       STA STBKEY
       LDY #8
       LDA DRB2
       ORA KMASK
       STA ROLLFL
ONEK3  ASL A
       BCC ONEK4
       DEY
       BNE ONEK3
       LDA STBKEY
       CMP #$FF
       BNE ONEK1
ONEK4  RTS
DEBKEY LDX #0
DEBK1  LDA #0
       STA KMASK
       LDA #<DEBTIM
       STA T2L
       LDA #>DEBTIM
       JMP DE1
TIBYTE JSR PHXY
       LDX TAPTR
       CPX #80
       BNE TIB1
       JSR TIBY1
TIB1   LDA TABUFF,X
       INX
       STX TAPTR
       JSR PLXY
       RTS
TIBY1  JSR TAISET
TIBY3  JSR GETTAP
       CMP #'#
       BEQ TIBY4
       CMP #$16
       BNE TIBY1
       BEQ TIBY3
TIBY4  LDX #0
TIBY5  JSR GETTAP
       STA TABUFF,X
       INX
       CPX #82
       BNE TIBY5
       LDA DRB
       AND #$CF
       STA DRB
       CLI
       JSR ADDBK1
       LDX #0
       LDA BLK
       BEQ TIBY5A
       CMP TABUFF,X
       BNE TIBY7
TIBY5A INX
       STX TAPTR
       INC BLK
       LDA TABUFF+81
       PHA
       LDA TABUFF+80
       PHA
       DEC INFLG
       JSR BKCKSM
       PLA
       CMP TABUFF+80
       BNE TIBY6
       PLA
       CMP TABUFF+81
       BNE TIBY7
       INC INFLG
       LDX #1
       RTS
TIBY6  PLA
TIBY7  PLA
       PLA
       PLA
       PLA
       JSR CKERO
       JMP COMIN
ADDBLK INC BLK
ADDBK1 INC PRIFLG
       LDA #18
       STA CURPO2
       LDA DIBUFF+18
       PHA
       LDA DIBUFF+19
       PHA
       LDX OUTFLG
       LDA #CR
       STA OUTFLG
       LDA BLK+1
       JSR NUMA
       STX OUTFLG
       PLA
       STA DIBUFF+19
       PLA
       STA DIBUFF+18
       DEC PRIFLG
       RTS
TAISET LDA #$37
       STA DDRB
       LDA TAPIN
       JSR TIOSET
       LDA #MOFF+DATIN
       STA PCR
       LDA #$FF
       STA T2L
SYNC   JSR RDBIT
       LSR CPIY
       ORA CPIY
       STA CPIY
       CMP #$16
       BNE SYNC
       LDX #$05
SYNC1  JSR GETTAP
       CMP #$16
       BNE SYNC
       DEX
       BNE SYNC1
       RTS
TIOSET BNE TIOS1
       LDA #$14
       BNE TIOS2
TIOS1  LDA #$24
TIOS2  STA DRB
       SEI
       RTS
GETTAP LDY #$08
GETA1  JSR RDBIT
       LSR CPIY
       ORA CPIY
       STA CPIY
       DEY
       BNE GETA1
       RTS
RDBIT  LDA TSPEED
       BMI RDBIT4
       JSR CKFREQ
RDBIT1 JSR CKFREQ
       BCS RDBIT1
       LDA DIV64
       PHA
       LDA #$FF
       STA DIV64
RDBIT2 JSR CKFREQ
       BCC RDBIT2
       PLA
       SEC
       SBC DIV64
       PHA
       LDA #$FF
       STA DIV64
       PLA
       EOR #$FF
       AND #$80
       RTS
RDBIT4 JSR CKFREQ
       BCC RDBIT4
       JSR CKFREQ
       JSR CKFREQ
       JMP PATC24
CKFREQ BIT DRB
       BMI CKF4
CKF1   BIT DRB
       BPL CKF1
       ADC $00
CKF2   LDA T2H
       PHA
       LDA T2L
       PHA
       LDA #$FF
       STA T2H
       LDA TSPEED
       BMI CKF3
       PLA
       CMP TSPEED
       PLA
       RTS
CKF3   PLA
       CMP TSPEED
CKF3A  PLA
       SBC #$FE
       RTS
CKF4   BIT DRB
       BMI CKF4
       BPL CKF2
OUTTTY PHA
       JSR PHXY
       STA STIY
       JSR DELAY
       LDA DRB
       AND #$FB
       STA DRB
       STA STIY+1
       JSR DELAY
       LDX #$08
       ROL STIY
       ROL STIY
       ROL STIY
OUTT1  ROR STIY
       LDA STIY
       AND #$04
       ORA STIY+1
       STA DRB
       PHP
       JSR DELAY
       PLP
       DEX
       BNE OUTT1
       LDA #$04
       ORA STIY+1
       STA DRB
       JSR DELAY
       JSR PLXY
       PLA
       CMP #LF
       BEQ OUTT2
       CMP #NULLC
       BEQ OUTT2
       JMP OUTDIS
OUTT2  RTS
OUTDP  JSR OUTPRI
       NOP
       NOP
       NOP
OUTDP1 JMP (DILINK)
OUTDIS PHA
       JSR PHXY
       CMP #CR
       BNE OUTD1
       LDX #0
       STX CURPO2
       BEQ OUTD5
OUTD1  JMP PATCH4
OUTD1A CPX #60
       BCC OUTD2
       JSR PLXY
       PLA
       RTS
OUTD2  STA DIBUFF,X
       INC CURPO2
       CPX #20
       BCC OUTD4
       JSR OUTD2A
       BMI OUTD7
OUTD2A TXA
       TAY
       LDX #19
OUTD3  STX STIY
       LDA DIBUFF,Y
       ORA #$80
       JSR OUTDD1
       DEY
       DEC STIY
       LDX STIY
       BPL OUTD3
       RTS
OUTD4  PHA
       ORA #$80
       JSR OUTDD1
       PLA
       AND #$80
       BNE OUTD7
       LDX CURPO2
OUTD5  CPX #20
       BCS OUTD7
       STX STIY
       LDA #$A0
       JSR OUTDD1
       INC STIY
       LDX STIY
       BNE OUTD5
       JMP OUTD7
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
OUTD7  JSR PLXY
       PLA
       RTS
OUTDD1 PHA
       TXA
       PHA
       LSR A
       LSR A
       TAX
       LDA #4
       CPX #0
       BEQ OUTDD3
OUTDD2 ASL A
       DEX
       BNE OUTDD2
OUTDD3 STA STIY+1
       PLA
       AND #03
       ORA STIY+1
       EOR #$FF
       STA RA
       TAX
       PLA
       PHA
       STA RB
       TXA
       EOR #$80
       STA RA
       NOP
       ORA #$7C
       STA RA
       LDA #$FF
       STA RA
       PLA
       RTS
       .WOR 0,0,0,0,0,0,0,0,0,0
       .WOR 0,0,0,0,0,0,0,0
       .WOR 0,0,0,0,0,0,0,0,0,0
       .WOR 0,0,0,0,0,0,0
       .byt 0
        .BYT 0,0,0,0,0,0
OUTPRI PHA
       JSR PHXY
       CMP #$0D
       BEQ OUTO1
       LDX CURPOS
       CPX #20
       BNE OUT04
OUTO1  PHA
       LDA #0
       LDX CURPOS
       STA CURPOS
       JSR OUTPR
       JSR IPST
       LDX #0
       PLA
       CMP #CR
       BEQ OUT05
OUT04  STA IBUFM,X
       INC CURPOS
       INX
       AND #$80
       BNE OUT05
       JSR OUTPR
OUT05  JSR PLXY
       PLA
       RTS
OUTPR  LDA #$20
OUTPR1 CPX #20
       BEQ OUTPR2
       STA IBUFM,X
       INX
       BPL OUTPR1
OUTPR2 RTS
IPST   BIT PRIFLG
       BPL IPO4
IPSO   JSR PINT
       JSR IPSU
IPO0   LDA #PRST+SP12+MON
       STA PCR
       JSR PAT23
       BNE IPO2
       JSR PAT23
       BNE IPO2
       JMP PRIERR
       NOP
       NOP
       NOP
       NOP
IPO2   JSR PRNDOT
       JSR PRNDOT
       LDA IDOT
       CMP #90
       BCC IPO2
IPO3   LDA #PRST+SP12+MOFF
       STA PCR
IPO4 RTS
PRIERR JSR CLR
       JSR PATCH5
       LDY #M12-M1
       JSR KEP
       JMP COMIN
PRNDOT LDA #0
       STA DRAH
PRDOT0 LDA IFR
       AND #MSP12
       BEQ PRDOT0
       LDA PCR
       EOR #$01
       STA PCR
       INC IDOT
       LDA IOUTU
       ORA DRB
       STA DRB
       LDA IOUTL
       STA DRAH
       LDA #<PRTIME
       STA T2L
       LDA #>PRTIME
       STA T2H
       JSR IPSU
       JSR DE2
       LDA #0
       STA DRAH
       LDA DRB
       AND #$FC
       STA DRB
       RTS
PINT   LDA #$FF
       STA IDIR
       LDA #5
       STA ICOL
       LDA #1
       STA IOFFST
       STA IMASK
       LDA #0
       STA IDOT
       RTS
IPSU   LDX #0
       JSR INCP
IPS1   LDA IBUFM,X
       AND #$3F
       TAY
       LDA #<JUMP
       JSR LDAY
       BIT IMASK
       BEQ IPS2
       LDA IBITL
       BEQ IPS3
       ORA IOUTL
       STA IOUTL
       BNE IPS2
IPS3   LDA IBITU
       ORA IOUTU
       STA IOUTU
IPS2   ASL IBITL
       ROL IBITU
       DEX
       DEX
       BPL IPS1
       LDA IOUTU
       AND #$3
       STA IOUTU
       RTS
INCP   LDA IDIR,X
       BPL OP03
       LDA ICOL,X
       BEQ OP04
       DEC ICOL,X
       BPL NEWCOL
OP04   LDA IOFFST,X
       BEQ OP07
       DEC IOFFST,X
       LDA #4
       STA ICOL,X
       BPL NEWCOL
OP07   INC IDIR,X
       BPL NEWROW
OP03   LDA ICOL,X
       CMP #4
       BEQ OP05
       INC ICOL,X
       BPL NEWCOL
OP05   LDA IOFFST,X
       BNE OP06
       STA ICOL,X
       INC IOFFST,X
       BPL NEWCOL
OP06   DEC IDIR,X
NEWROW ASL IMASK,X
NEWCOL LDA #0
       STA IOUTL,X
       STA IOUTU,X
       STA IBITU,X
       LDA #1
       STA IBITL,X
       LDA ICOL,X
       ASL A
       TAY
       LDA MTBL,Y
       STA JUMP,X
       LDA MTBL+1,Y
       STA JUMP+1,X
       LDA #18
       ORA IOFFST,X
       TAX
       RTS
TOBYTE JSR PHXY
       LDX TAPTR2
       JSR BKCK2
       INX
       STX TAPTR2
       CPX #80
       BNE TABY3
       JSR BKCKSM
       JSR TAOSET
       LDA #'#
       JSR OUTTAP
TABY2  JSR CKBUFF
       JSR OUTTAP
       INX
       CPX #83
       BNE TABY2
       LDA DRB
       AND #$CF
       STA DRB
       CLI
       LDA #0
       STA TAPTR2
       LDA #T1I
       STA ACR
       JSR PAT22
       LDA BLKO
       JSR TOBYTE
TABY3  JSR PLXY
       RTS
CKBUFF LDA INFLG
       CMP OUTFLG
       BNE CBUFF1
       CMP #'T
       BNE CBUFF1
       SEC
       LDA TABUF2,X
       RTS
CBUFF1 CLC
       LDA TABUFF,X
       RTS
BKCKSM LDA #0
       STA TABUFF+80
       STA TABUFF+81
       LDX #79
BKCK1  JSR CKBUFF
       CLC
       ADC TABUFF+80
       STA TABUFF+80
       BCC *+5
       INC TABUFF+81
       DEX
       BPL BKCK1
       LDX #80
       LDA TABUFF+80
       JSR BKCK2
       INX
       LDA TABUFF+81
BKCK2  PHA
       JSR CKBUFF
       PLA
       BCS BKCK3
       STA TABUFF,X
       RTS
BKCK3  STA TABUF2,X
       RTS
TAOSET JSR SETSPD
       LDA TAPOUT
       JSR TIOSET
       LDA #DATOUT+MOFF
       STA PCR
       LDA #T1FR
       STA ACR
       LDA #00
       STA T1CH
       LDX GAP
TAOS1  LDA #$16
       JSR OUTTAP
       JSR OUTTAP
       JSR OUTTAP
       JSR OUTTAP
       DEX
       BNE TAOS1
       RTS
OUTTAP STX CPIY+3
       LDY #$07
       STY STIY
       LDX TSPEED
       BMI OUTTA1
       PHA
TRY    LDY #2
       STY STIY+1
ZON    LDX NPUL,Y
       PHA
ZON1   LDA TIMG,Y
       STA T1LL
       LDA #0
       STA T1LH
ZON2   BIT IFR
       BVC ZON2
       LDA T1L
       DEX
       BNE ZON1
       PLA
       DEC STIY+1
       BEQ SETZ
       BMI ROUT
       LSR A
       BCC ZON
SETZ   LDY #0
       BEQ ZON
ROUT   DEC STIY
       BPL TRY
ROUT1  PLA
       LDX CPIY+3
       RTS
OUTTA1 PHA
       STA STIY+1
OUTTA2 LDX #2
       LDA #$D0
       STA T1LL
       LDA #00
       STA T1LH
       JSR PATC25
       LSR STIY+1
       BCS OUTTA3
       LDA #$A0
       STA T1LL
       LDA #$01
       STA T1LH
OUTTA3 JSR PATC25
       DEX
       BPL OUTTA3
       DEY
       BPL OUTTA2
       JMP ROUT1
       NOP
       NOP
SETSPD LDA TSPEED
       ROR A
       LDA #12
       BCC SETSP1
       LDA #4
SETSP1 STA NPUL
       LDA #18
       BCC SETSP2
       LDA #6
SETSP2 STA TIMG+1
       RTS
MTBL   .WOR COL0,COL1,COL2,COL3,COL4
COL0   .BYT $3E,$7E,$7F,$3E,$7F,$7F,$7F,$3E
       .BYT $7F,$00,$20,$7F,$7F,$7F,$7F,$3E
       .BYT $7F,$3E,$7F,$46,$01,$3F,$07,$7F
       .BYT $63,$07,$61,$7F,$03,$00,$02,$40
       .BYT $00,$00,$00,$14,$24,$63,$60,$00
       .BYT $00,$00,$14,$08,$40,$08,$40,$60
       .BYT $3E,$44,$62,$41,$18,$27,$3C,$01
       .BYT $36,$46,$00,$40,$08,$14,$41,$02
COL1   .BYT $41,$09,$49,$41,$41,$49,$09,$41
       .BYT $08,$41,$40,$08,$40,$02,$06,$41
       .BYT $09,$41,$09,$49,$01,$40,$18,$20
       .BYT $14,$08,$51,$41,$04,$00,$01,$40
       .BYT $00,$00,$07,$7F,$2A,$13,$4E,$04
       .BYT $1C,$41,$08,$08,$30,$08,$00,$10
       .BYT $51,$42,$51,$41,$14,$45,$4A,$71
       .BYT $49,$49,$00,$34,$14,$14,$41,$01
COL2   .BYT $5D,$09,$49,$41,$41,$49,$09,$41
       .BYT $08,$7F,$41,$14,$40,$0C,$08,$41
       .BYT $09,$51,$19,$49,$7F,$40,$60,$18   P -- W
       .BYT $08,$78,$49,$41,$08,$41,$01,$40
       .BYT $00,$4F,$00,$14,$7F,$08,$59,$02
       .BYT $22,$22,$3E,$3E,$00,$08,$00,$08
       .BYT $49,$7F,$51,$49,$12,$45,$49,$09
       .BYT $49,$49,$44,$00,$22,$14,$22,$51
COL3   .BYT $55,$09,$49,$41,$22,$49,$09,$49
       .BYT $08,$41,$3F,$22,$40,$02,$30,$41
       .BYT $09,$21,$29,$49,$01,$40,$18,$20
       .BYT $14,$08,$45,$00,$10,$41,$01,$40
       .BYT $00,$00,$07,$7F,$2A,$64,$26,$01
       .BYT $41,$1C,$08,$08,$00,$08,$00,$04
       .BYT $45,$40,$49,$55,$7F,$45,$49,$05
       .BYT $49,$29,$00,$00,$41,$14,$14,$09
COL4   .BYT $1E,$7E,$36,$22,$1C,$41,$01,$7A
       .BYT $7F,$00,$01,$41,$40,$7F,$7F,$3E
       .BYT $06,$5E,$46,$31,$01,$3F,$07,$7F
       .BYT $63,$07,$43,$00,$60,$7F,$02,$40
       .BYT $00,$00,$00,$14,$12,$63,$50,$00
       .BYT $00,$00,$14,$08,$00,$08,$00,$03
       .BYT $3E,$40,$46,$22,$10,$39,$31,$03
       .BYT $36,$1E,$00,$00,$41,$14,$08,$06
ROW1   .BYT $20,$08,$00,$0D,$00,$00,$00,$00
ROW2   .BYT $00,$60,'\',$00,$00,$00,$7F,$00
ROW3   .BYT '.LP-:0;/'
ROW4   .BYT 'MJIO98K,'
ROW5   .BYT 'BGYU76HN'
ROW6   .BYT 'CDRT54FV'
ROW7   .BYT 'ZAWE32SX'
ROW8   .BYT $00,$00,$1B, 'Q1',$5E,']['
REGQ   LDA REGF
       BEQ DISASM
       JSR REG1
       JSR CRCK
DISASM JSR PRBL2
       JSR PRPC
       LDY #0
       JSR PCLLD
       TAY
       LSR A
       BCC IEVEN
       LSR A
       BCS ERR
       CMP #$22
       BEQ ERR
       AND #7
       ORA #$80
IEVEN  LSR A
       TAX
       LDA MODE,X
       BCS RTMODE
       LSR A
       LSR A
       LSR A
       LSR A
RTMODE AND #$F
       BNE GETFMT
ERR    LDY #$80
       LDA #0
GETFMT TAX
       LDA MODE2,X
       STA FORMA
       AND #3
       STA LENGTH
       TYA
       AND #$8F
       TAX
       TYA
       LDY #3
       CPX #$8A
       BEQ MNNDX3
MNNDX1 LSR A
       BCC MNNDX3
       LSR A
MNNDX2 LSR A
       ORA #$20
       DEY
       BNE MNNDX2
       INY
MNNDX3 DEY
       BNE MNNDX1
       PHA
       JSR PCLLD
       JSR NUMA
       JSR PRBL2
       PLA
       TAY
       LDA MNEML,Y
       STA LMNEM
       LDA MNEMR,Y
       STA RMNEM
       LDX #3
PRMN1  LDA #0
       LDY #5
PRMN2  ASL RMNEM
       ROL LMNEM
       ROL A
       DEY
       BNE PRMN2
       ADC #$BF
       JSR OUTALL
       DEX
       BNE PRMN1
       JSR PRBL2
       LDX #6
       LDA #0
       STA STIY+2
PRADR1 CPX #3
       BNE PRADR3
       LDY LENGTH
       BEQ PRADR3
PRADR2 LDA FORMA
       CMP #$E8
       JSR PCLLD
       BCS RELADR
       PHA
       LDA STIY+2
       BNE MR11A
       INC STIY+2
MR11A  PLA
       JSR NUMA
       DEY
       BNE PRADR2
PRADR3 ASL FORMA
       BCC PRADR4
       LDA CHAR1-1,X
       JSR OUTALL
       LDA CHAR2-1,X
       BEQ PRADR4
       JSR OUTALL
PRADR4 DEX
       BNE PRADR1
       RTS
RELADR JSR PCADJ3
       TAX
       INX
       BNE PRNTYX
       INY
PRNTYX TYA
       JMP WRAX
PRPC   LDA SAVPC+1
       LDX SAVPC
       JSR WRAX
PRBL2  LDA #$20
       JMP OUTALL
       LDA LENGTH
       SEC
PCADJ3 LDY SAVPC+1
       TAX
       BPL PCADJ4
       DEY
PCADJ4 ADC SAVPC
       BCC RTS1
       INY
RTS1   RTS
MODE   .BYT $40,2,$45,3,$D0,8,$40,9
       .BYT $30,$22,$45,$33,$D0,8,$40,9
       .BYT $40,2,$45,$33,$D0,8,$40,9
       .BYT $40,2,$45,$B3,$D0,8,$40,9
       .BYT 0,$22,$44,$33,$D0,$8C,$44,0
       .BYT $11,$22,$44,$33,$D0,$8C,$44,$9A
       .BYT $10,$22,$44,$33
       .BYT $D0,8,$40,9
       .BYT $10,$22,$44,$33,$D0,8,$40,9
       .BYT $62,$13,$78,$A9
MODE2  .BYT 0,$21,1,2,0,$80,$59,$4D
       .BYT $11,$12,6,$4A,5,$1D
CHAR1  .BYT ',',$29,',#(','.'
CHAR2  .BYT 'Y',0,'X',0,0,'A'
MNEML  .BYT $1C,$8A,$1C,$23,$5D,$8B,$1B
       .BYT $A1
       .BYT $9D,$8A,$1D,$23,$9D,$8B,$1D,$A1
       .BYT 0,$29,$19,$AE,$69,$A8,$19,$23
       .BYT $24,$53,$1B,$23,$24,$53,$19,$A1
       .BYT 0,$1A,$5B,$5B,$A5,$69,$24,$24
       .BYT $AE,$AE,$A8,$AD,$29,0,$7C,0
       .BYT $15,$9C,$6D,$9C,$A5,$69,$29,$53
       .BYT $84,$13,$34,$11,$A5,$69,$23,$A0
MNEMR  .BYT $D8,$62,$5A,$48,$26,$62,$94
       .BYT $88
       .BYT $54,$44,$C8,$54,$68,$44,$E8,$94
       .BYT 0,$B4,8,$84,$74,$B4,$28,$6E
       .BYT $74,$F4,$CC,$4A,$72,$F2,$A4,$8A
       .BYT 0,$AA,$A2,$A2,$74,$74,$74,$72
       .BYT $44,$68,$B2,$32,$B2,0,$22,0
       .BYT $1A,$1A,$26,$26,$72,$72,$88,$C8
       .BYT $C4,$CA,$26,$48,$44,$44,$A2,$C8
EDIT   JSR CRLOW
       LDY #EMSG1-M1
       JSR KEP
       JSR CRLOW
EDIO   JSR FROM
       BCS EDIO
       LDA CKSUM
       BEQ *+5
       JSR WRITAZ
       LDX #1
EDI1   LDA ADDR,X
       STA TEXT,X
       STA BOTLN,X
       STA S1,X
       DEX
       BPL EDI1
       JSR BLANK2
EDI2   JSR TO
       BCS EDI2
       JSR TOPNO
       LDA CKSUM
       BEQ EDI4
       JSR SAVNOW
EDI3   JSR EDI
       BCC EDI3
       LDA #0
       STA ADDR
       JSR WRITAZ
EDI4   LDA ADDR
       STA END
       LDA ADDR+1
       STA END+1
       JSR SAVNOW
EDI5   JSR EDI
       BCC EDI5
       LDA END+1
       CMP ADDR+1
       BEQ EDI7
       BCS EDI8
EDI6   JSR TOPNO
       LDA #0
       STA (NOWLN),Y
       JSR CRLOW
       LDA #'R
       JMP ENTRY
EDI7   LDA END
       BEQ EDI6
EDI8   LDA #0
       STA ADDR
       JMP MEMERR
EDI    LDY #0
       JSR PATCH6
       PHA
       LDA #$AA
       JSR SADDR
       BNE EDI2B
       PLA
       JSR SADDR
       INC ADDR+1
       CLC
       RTS
EDI2B  SEC
       PLA
       RTS
REENTR JSR CRCK
TP     JSR TOPNO
       JMP INO3A
DNNO   JSR ATTOP
       BCC DOW1
       JSR PLNE
       JMP ERRO
DOW1   LDY #0
       JSR SUB
DOW2   JSR SUB
       JSR ATTOP
       BCS UP4
       LDA (NOWLN),Y
       CMP #CR
       BNE DOW2
       JMP AD1
UP     JSR UPNO
       JSR PLNE
       JSR ATBOT
       BCC UP4
       LDY #EMSG2-M1
       JMP KEP
UPNO   LDY #0
       JSR ATBOT
       BCC UP1
       JMP ENDERR
UP1    LDA (NOWLN),Y
       BEQ UP4
       INY
       CMP #CR
       BNE UP1
       TYA
       JSR ADDA
UP4    RTS
BT     JSR SETBOT
DOWN   JSR DNNO
PLNE   LDY #0
PO2    LDA (NOWLN),Y
       BEQ PO1
       CMP #CR
       BEQ PO1
       JSR OUTALL
       STA DIBUFF,Y
       INY
       JMP PO2
PO1    STY LENGTH
       STY OLDLEN
PO3    LDY OUTFLG
       CPY #CR
       BEQ PO0
       JMP CRLF
PO0    JMP CRCK
DLNE   JSR KIFLG
       NOP
       NOP
       NOP
       JSR PLNE
       JSR ATBOT
       BCS PLNE
       LDY #0
       STY LENGTH
       JSR REPLAC
       JMP PLNE
IN     JSR INL
       JSR UP
       JMP ERRO
INL    JSR KIFLG
       LDY #0
       STY OLDLEN
       JSR PROMPT
       JSR CLR
INO2   JSR INALL
       JSR PATC12
       CMP #$7F
       JMP PATC17
INO2A  CMP #LF
       BEQ INO2
       CMP #CR
       BEQ INO3
       CPY #60
       BCS INO3B
       STA DIBUFF,Y
       INY
       CPY #60
       BNE INO2
INO3B  LDY #60
       LDA #$01
       ORA PRIFLG
       STA PRIFLG
       STY CURPO2
       BNE INO2
INO3   STY LENGTH
       CPY #0
       BNE INO5
       LDA COUNT
       BNE INO5
       JSR CRCK
       JSR PATC13
INO3A  JSR PLNE
       JSR UPNO
       JSR DNNO
       JMP ERRO
INO5   JSR REPLAC
       JMP CRCK
INPU   JSR WHEREI
       LDY INFLG
       CPY #'T
       BEQ INPU1
       JSR CRLOW
INPU1  JSR INL
       JSR UPNO
       JMP INPU1
LST    JSR PSL1
       JSR GCNT
       JSR CRLOW
       JSR WHEREO
       JMP LSTO2
LSTO1  JSR RCHEK
       JSR DONE
       BEQ LST3
LSTO2  JSR PLNE
       JSR UPNO
       JSR ATBOT
       BCC LSTO1
LST3   JSR PO3
       JSR PATC14
       JMP ENDERR
FCHAR  JSR FCH
FCHA1  LDA CURPO2
       PHA
       JSR CLR
       JSR PLNE
       PLA
       STA CURPO2
       RTS
FCH    LDY #0
       JSR PROMPT
FC1    JSR RDRUB
       CMP #$D
       BNE FC3
       CPY #0
       BNE FC3
FC2    JSR UPNO
       JMP FC5
FC3    CMP #CR
       BEQ FC4
       STA STRING,Y
       INY
       CPY #20
       BNE FC1
       JMP ERROR
FC4    JSR CRCK
       STY STIY+2
FC5    LDY #0
       STY CURPO2
FC6    LDY CURPO2
       LDX #0
FC7    LDA (NOWLN),Y
       BNE FC8
       JMP ENDERR
FC8    CMP #CR
       BEQ FC2
       CMP STRING,X
       BEQ FC9
       INC CURPO2
       JMP FC6
FC9    INY
       INX
       CPX STIY+2
       BNE FC7
       RTS
STOP   JSR CRLOW
       JMP COMIN
CHNG   JSR CFLG
       JSR FCHAR
CHN1   JSR READ
       CMP #CR
       BEQ CHN2
       JSR FC2
       JSR FCHA1
       JMP CHN1
CHN2   LDA STIY+2
       STA OLDLEN
       LDA CURPO2
       PHA
       JSR ADDA
       JSR CLR
       LDY #M3-M1
       JSR KEP
       LDY #0
       JSR INO2
       PLA
       TAX
       BEQ CHN4
CHN3   JSR SUB
       DEX
       BNE CHN3
CHN4   JMP PLNE
CFLG   LDA #1
       BNE KI2
KIFLG  LDA #0
KI2    STA COUNT
       RTS
TOPNO  LDA TEXT
       LDX TEXT+1
TPO1   STA NOWLN
       STX NOWLN+1
       RTS
SETBOT LDA BOTLN
       LDX BOTLN+1
       STA SAVE
       STX SAVE+1
       JMP TPO1
RESNOW LDA ADDR
       STA NOWLN
       LDA ADDR+1
       STA NOWLN+1
       RTS
ATTOP LDA NOWLN
       CMP TEXT
       BNE ATO1
       LDA NOWLN+1
       CMP TEXT+1
       BNE ATO1
       SEC
       RTS
ATBOT  LDA NOWLN
       LDX NOWLN+1
       CMP BOTLN
       BNE ATO1
       CPX BOTLN+1
       BNE ATO1
ATO2   SEC
       RTS
ATO1   CLC
       RTS
ATEND  LDA BOTLN
       LDX BOTLN+1
       CPX END+1
       BCC ATO1
       BNE ATO2
       CMP END
       BCC ATO1
       BCS ATO2
NOWS1  LDA NOWLN
       LDX NOWLN+1
       JMP ADDS1A
ADDRS1 LDA ADDR
       LDX ADDR+1
ADDS1A STA S1
       STX S1+1
       RTS
SUB    DEC NOWLN
       LDA NOWLN
       CMP #$FF
       BNE SUB1
       DEC NOWLN+1
SUB1   RTS
AD1    LDA #1
ADDA   CLC
       ADC NOWLN
       STA NOWLN
       BCC ADDA1
       INC NOWLN+1
ADDA1  RTS
SAVNOW LDA NOWLN
       STA ADDR
       LDA NOWLN+1
       STA ADDR+1
REP2   RTS
REPLAC LDY LENGTH
       CPY OLDLEN
       BNE R2W
       BEQ R87
R8     LDA #CR
       STA (NOWLN),Y
       JSR GOGO
R87    DEY
       CPY #$FF
       BEQ REP2
R88    LDA DIBUFF,Y
       STA (NOWLN),Y
       JSR GOGO
       DEY
       BPL R88
       RTS
R2W    BCS R100
       JSR SAVNOW
       JSR ADDRS1
       LDA OLDLEN
       SEC
       SBC LENGTH
       LDY LENGTH
       BNE RQP
       LDX COUNT
       BNE RQP
       ADC #0
RQP    PHA
       CLC
       ADC S1
       STA S1
       BCC R6
       INC S1+1
R6     LDA #<S1
       JSR LDAY
       STA (NOWLN),Y
       JSR GOGO
       TAX
       LDA S1
       CMP BOTLN
       BNE R5
       LDA S1+1
       CMP BOTLN+1
       BEQ R7
R5     JSR AD1
       INC S1
       BNE R55
       INC S1+1
R55    JMP R6
R7     JSR RESNOW
       PLA
       STA CPIY
       LDA BOTLN
       SEC
       SBC CPIY
       STA BOTLN
       BCS R9
       DEC BOTLN+1
R9     LDA COUNT
       BNE R10
       LDY LENGTH
       BNE R11
R10    LDY LENGTH
       BNE R87
       RTS
R11    JMP R8
R100   LDA LENGTH
       SEC
       SBC OLDLEN
       LDY OLDLEN
       BNE R101
       ADC #0
R101   PHA
       JSR SAVNOW
       JSR SETBOT
       LDY #0
R102   LDA (NOWLN),Y
       CMP #0
       BEQ R108
       JSR AD1
       JMP R102
R108   PLA
       PHA
       CLC
       ADC BOTLN
       STA BOTLN
       BCC R103
       INC BOTLN+1
R103   JSR ATEND
       BCC R107
       LDA SAVE
       STA BOTLN
       LDA SAVE+1
       STA BOTLN+1
       JMP ENDERR
R107   JSR NOWS1
       PLA
       CLC
       ADC NOWLN
       STA NOWLN
       BCC R104
       INC NOWLN+1
R104   LDA #<S1
       JSR LDAY
       STA (NOWLN),Y
       JSR GOGO
       LDA S1
       CMP ADDR
       BNE R105
       LDA S1+1
       CMP ADDR+1
       BEQ R106
R105   JSR SUB
       DEC S1
       LDA S1
       CMP #$FF
       BNE R1051
       DEC S1+1
R1051  JMP R104
R106   JSR RESNOW
       JMP R9
GOGO   CMP (NOWLN),Y
       BEQ GOGO1
       LDA NOWLN
       STA ADDR
       LDA NOWLN+1
       STA ADDR+1
       JMP MEMERR
GOGO1  RTS
ENDERR JSR CLR
       LDY #EMSG2-M1
       JSR KEP
       JSR DNNO
       JSR TTYTST
       BNE ENDE2
       JSR CRLOW
ENDE2  JMP ERRO
ERROR  JSR LL
       JSR QM
ERRO   JSR CLR
       LDX #$FF
COM = ERRO
       TXS
       JSR LL
       CLD
       JSR COMM
       JMP COM
COMM   LDX #0
       JSR PATCH8
ENTRY  LDX #COMCN1
CD02   CMP COMTBL,X
       BEQ CFND1
       DEX
       BPL CD02
       JSR QM
       JSR CRCK
       JMP ERRO
CFND1  JSR PATC15
       LDA HTBL+1,X
       STA S1+1
       JMP (S1)
COMCN1 = 11
COMTBL .BYT 'K RIUDLTBFQC'
HTBL   .WOR DLNE,PLNE,INPU,IN,DOWN,UP
       .WOR LST,TP,BT,FCHAR,STOP,CHNG
MREAD  TYA
       PHA
       LDY #0
       LDA (NOWLN),Y
       STA CPIY
       JSR AD1
       PLA
       TAY
       LDA CPIY
       RTS
TYPTR1 .BYT 00,02,00,08,$F2,$FF,$80,01
       .BYT $C0,$E2,$C0,$C0,$FF,00,00
TYPTR2 .BYT 08,00,$10,$80,$40,$C0,00,$C0
       .BYT $00,$40,00,00,$E4,$20,$80
CORR   .BYT 00,$FC,00,08,08,$F8,$FC,$F4
       .BYT $0C,$10,04,$F4,00,$20,$10
SIZEM  .BYT 00,00,$0F,01,01,01,$11,$11
       .BYT 02,02,$11,$11,02,$12,00
STCODE .BYT $00,$08,$10,$18,$20,$28,$30,$38
       .BYT $40,$48,$50,$58,$60,$68,$70,$78
       .BYT $80,$88,$90,$98,$AC,$A8,$B0,$B8
       .BYT $CC,$C8,$D0,$D8,$EC,$E8,$F0,$F8
       .BYT $0C,$2C,$4C,$4C,$8C,$AC,$CC,$EC
       .BYT $8A,$9A,$AA,$BA,$CA,$DA,$EA,$FA
       .BYT $0E,$2E,$4E,$6E,$8E,$AE,$CE,$EE
       .BYT $0D,$2D,$4D,$6D,$8D,$AD,$CD,$ED
TYPTB  .BYT 13,13,12,13,14,13,12,13
       .BYT 13,13,12,13,13,13,12,13
       .BYT 15,13,12,13,9,13,12,13
       .BYT 8,13,12,13,8,13,12,13
       .BYT 15,6,11,11,4,10,8,8
       .BYT 13,13,13,13,13,15,13,15
       .BYT 7,7,7,7,5,9,3,3
       .BYT 1,1,1,1,2,1,1,1
MNEENT LDA SAVPC
       STA ADDR
       LDA SAVPC+1
       STA ADDR+1
STARTM JSR CRCK
       LDA #0
       STA CODFLG
       JSR BLANK
       JSR WRITAZ
       JSR BLANK2
       JSR BLANK2
       JMP MNEM
MODEM  LDA #00
       STA TMASK1
       STA TMASK2
       JSR BLANK
       LDY TYPE
       SEC
PNTLUP ROR TMASK1
       ROR TMASK2
       DEY
       BNE PNTLUP
       LDY TYPE
       CPY #$0D
       BNE RDADDR
       LDX #00
       JMP OPCOMP
RDADDR LDY #06
       LDA #'Q'
CLRLUP STA ADFLD-1,Y
       DEY
       BNE CLRLUP
       JSR RDRUB
       CMP #$20
       BEQ RDADDR
STORCH STA ADFLD,Y
       INY
       CPY #07
       BCS TRY56
       JSR RDRUB
       CMP #$20
       BNE STOR1
       INC CODFLG
       BNE EVAL
STOR1  CMP #$0D
       BNE STORCH
EVAL   STY TEMPX
       LDA ADFLD
       CMP #'#'
       BEQ HATCJ
       CMP #'('
       BEQ PAREN
       LDA TEMPX
       CMP #01
       BNE TRYZP
ACCUM  LDX #01
       JMP OPCOMP
TRYZP  CMP #$02
       BNE TRY34
       LDA TYPE
       CMP #$0C
       BNE ZPAGE
       LDX #02
       JMP OPCOMP
ZPAGE  LDX #05
       JMP OPCOMP
HATCJ  JMP HATCH
TRY34  LDA #04
       CMP TEMPX
       BCC ABSIND
       LDX #02
       JSR XORYZ
       BNE ABSOL
       BCC ZPX
ZPY    LDX #03
       JMP OPCOMP
ZPX    LDX #04
       JMP OPCOMP
TRY56  BCS ERRORM
ABSIND JSR XORY
       BNE ERRORM
       BCC ABSX
ABSY   LDA #09
       CMP TYPE
       BNE ABSY1
       LDX #$0E
       BNE OPCOMP
ABSY1  LDX #$08
       BNE OPCOMP
ABSX   LDX #$09
       BNE OPCOMP
PAREN  LDA ADFLD+3
       CMP #','  ;(HHX) (HH),Y ARE OK TOO
       BEQ INDX
       CMP #'X'  ;X IN 4TH POSITION = (HHX)
       BNE TRYINY
INDX   LDX #$0B
       BNE OPCOMP
TRYINY CMP #')'  ;')' IN 4TH POS = (HH)Y OR (HH),Y
       BNE TRYJMP
       JSR XORY
       BNE ERRORM
       BCC ERRORM
       LDX #$0A
       BNE OPCOMP
TRYJMP LDA ADFLD+5
       CMP #')'
       BNE ERRORM
       LDA TYPE
       CMP #$0B
       BNE ERRORM
       LDX #$0D
       BNE OPCOMP
ABSOL  LDA TYPE
       CMP #$0C
       BNE ABSOL1
       LDX #$02
       JMP OPCOMP
ABSOL1 LDX #$0C
       BNE OPCOMP
HATCH  LDA TYPE
       CMP #01
       BEQ IMMED1
       LDX #07
       BNE OPCOMP
IMMED1 LDX #06
       BNE OPCOMP
ERRORM JSR CKERO0
        JMP STARTM
OPCOMP  LDA TYPTR1,X
        BEQ OPCMP1
        AND TMASK1
        BNE VALID
OPCMP1  LDA TYPTR2,X
        AND TMASK2
        BEQ ERRORM
VALID   CLC
        LDA CORR,X
        ADC OPCODE
        STA OPCODE
        LDA SIZEM,X
        CMP #00
        BEQ ONEBYT
        CMP #$0F
        BEQ BRNCHC
        STA TEMPA
        AND #$0F
        TAY
        STA BYTESM
        INC BYTESM
        LDA TEMPA
        AND #$F0
        LSR A
        LSR A
        LSR A
        LSR A
        TAX
        JSR CONVRT
        BCS ERRORM
        BCC STASH
BRNCHC  JMP BRCOMP
CONVRT  LDA ADFLD,X
        JSR HEX
        BCS ERRFLG
        INX
        LDA ADFLD,X
        INX
        JSR PACK
        BCS ERRFLG
        STA OPCODE,Y
        DEY
        BNE CONVRT
        CLC
ERRFLG  RTS
STASH   LDY BYTESM
        DEY
STSHLP  LDA OPCODE,Y
        JSR SADDR
        CPY #00
        BEQ FORMDS
        DEY
        CLV
        BVC STSHLP
ONEBYT  LDA #01
        STA BYTESM
        BNE STASH
FORMDS  JSR CLR
        JSR CGPC1
        JSR TTYTST
        BNE FORMD1
        JSR BLANK2
        JSR BLANK2
        BNE FORMD2
FORMD1  JSR DISASM
        JSR CRCK
        LDA CODFLG
        BEQ FORM1
        JSR BLANK
        JSR PRPC
FORMD2  LDX BYTESM
        LDY #00
DISPLY  LDA #<ADDR
        JSR LDAY
        JSR NUMA
        JSR BLANK
        INY
        DEX
        BNE DISPLY
FORM1   LDY BYTESM
        JSR NXTADD
        JMP PATC16
BRCOMP  LDA TEMPX
        CMP #02
        BNE COMPBR
        LDX #00
        LDY #01
        JSR CONVRT
        BCS ERRJMP
        LDA #02
        STA BYTESM
        JMP STASH
COMPBR  LDX #00
        LDY #02
        JSR CONVRT
        BCS ERRJMP
        LDA ADDR+1
        STA MOVAD+1
        LDA ADDR
        CLC
        ADC #02
        STA MOVAD
        BCC CMPBR1
        INC MOVAD+1
CMPBR1  SEC
        LDA OPCODE+1
        SBC MOVAD
        STA OPCODE+1
        LDA OPCODE+2
        SBC MOVAD+1
        STA OPCODE+2
        CMP #00
        BEQ FORWRD
        CMP #$FF
        BEQ BACKWD
ERRJMP  JMP ERRORM
BACKWD  LDA OPCODE+1
        BMI OK
        BPL ERRJMP
FORWRD  LDA OPCODE+1
        BPL OK
        BMI ERRJMP
OK      LDA #02
        STA BYTESM
        JMP STASH
XORY    LDX #04
XORYZ   LDA ADFLD,X
        CMP #','
        BNE XORY1
        INX
        LDA ADFLD,X
XORY1   CMP #'X'
        BEQ ISX
        CMP #'Y'
XORYRT
        RTS
ISX     CLC
        BCC XORYRT
MNEM    LDY #00
        STY OPCODE
        STY OPCODE+1
        STY OPCODE+2
        STY MOVAD
RDLUP   JSR RDRUB
        CMP #'*'       ;COMMAND TO LOAD POINTER
        BEQ STLOAD
        CMP #$20
        BEQ RDLUP
        AND #$1F
        STA CH,Y
        TYA
        TAX
        INC CH,X
        INY
        CPY #03
        BNE RDLUP
        LDY #03
OUTLUP  LDA CH-1,Y
        LDX #05
INLUP   LSR A
        ROR MOVAD
        ROR MOVAD+1
        DEX
        BNE INLUP
        DEY
        BNE OUTLUP
        LDX #$40
SRCHLP  LDA MOVAD
SRCHM   CMP MNEML-1,X
        BEQ MATCH
        DEX
        BNE SRCHM
        BEQ MATCH1
MATCH   LDA MOVAD+1
        CMP MNEMR-1,X
        BEQ GOTIT
        DEX
        BNE SRCHLP
MATCH1  JMP ERRORM
GOTIT   LDA TYPTB-1,X
        STA TYPE
        LDA STCODE-1,X
        STA OPCODE
        JMP MODEM
STLO    LDA #'*
        JSR OUTPUT
STLOAD  JSR ADDIN
        BCS STLO
        JMP PATC16
        .BYT 'A'
PATCH1  SEC
        SBC #44
        STA CNTL30
        RTS
CUREAD  TXA
        PHA
        LDX CURPO2
        CPX #20
        BCS PAT2A
        LDA #$DE
        JSR OUTDD1
PAT2A   PLA
        TAX
        JMP READ
RED1    JSR READ
        JMP RED2
PATCH4  LDX CURPO2
        CMP #$8D
        BNE PAT4A
        LDA #$A0
        JSR OUTDD1
        JSR CLR
        JMP OUTD7
PAT4A   JMP OUTD1A
PATCH5  STA PRIFLG
        JMP IPO3
PATCH6  LDA #<ADDR
        JMP LDAY
PATCH8  JSR READ
        PHA
        JSR EQUAL
        LDA #'<
        JSR OUTPUT
        PLA
        PHA
        CMP #CR
        BEQ PATC8C
        JSR OUTPUT
PATC8C  LDA #'>
        JSR OUTPUT
        PLA
        RTS
PATCH9  CMP #$F7
        BCS PAT9A
        CMP TSPEED
        JMP CKF3A
PAT9A   CMP TSPEED
        PLA
        CMP #$FF
PAT9B   RTS
PATC10  JSR CRLF
        JMP STA1
PATC11  BEQ PAT9B
        CMP #'L
        BEQ PAT9B
        JMP PROMP1
PATC12  PHA
        LDA PRIFLG
        AND #$F0
        STA PRIFLG
        PLA
        RTS
PATC13  LDA INFLG
        CMP #'T
        BNE PAT9B
        JMP DU14
PATC14  LDA OUTFLG
        CMP #'T
        BNE PAT9B
        JMP DU11
PATC15  JSR CRLF
        TXA
        ASL A
        TAX
        LDA HTBL,X
        STA S1
        RTS
PATC16  JSR CGPC1
        JMP STARTM
PATC17  BEQ PAT17B
        CMP #0
        BEQ PAT17A
        JMP INO2A
PAT17A  JSR INALL
        CMP #$7F
        BNE PAT17A
PAT17B  JMP INO2
PATC18  JSR PATC12
        PHA
        JSR TTYTST
        BNE PAT18A
        PLA
        RTS
PAT18A  JSR LL
        JSR IPST
        JSR CLR
        JSR BLANK
        JSR CLR
        PLA
        RTS
PAT19   CLD
        JSR CRCK
        JMP STA1
PAT20   BEQ VECK4
        CLC
        ADC #4
        TAX
VECK5   JSR INALL
        DEX
        BNE VECK5
        JMP VECK1
VECK4   JMP DU13
PAT21   LDY #0
PAT12A  LDA POMSG,Y
        BEQ PAT12B
        JSR OUTPUT
        INY
        BNE PAT12A
PAT12B  JSR CRLF
        JSR CRLF
        JMP START
POMSG   .BYT '  ROCKWELL AIM 65'
        .BYT 0
PAT22   INC BLKO
        JMP ADDBK1
PAT23   LDA #$FF
        STA DI1024
PAT23A  LDA RINT
        BMI PAT23B
        LDA IFR
        AND #MPRST
        BEQ PAT23A
        RTS
PAT23B LDA #0
       RTS
PATC24 JSR CKFREQ
       ROR A
       AND #$80
       RTS
PATC25 BIT IFR
       BVC PATC25
       LDA T1L
       RTS
       .WOR 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
       .WOR 0,0,0,0,0,0,0,0,0,0
       .BYT $FA
       .WOR NMIV1,RSET,IRQV1
       .END A0/1
