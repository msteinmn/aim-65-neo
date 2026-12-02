C     BIGFAC.FOR - 32-bit INTEGER*4 Factorials & Sum of Cubes
      PROGRAM BIGFAC
      INTEGER I
      INTEGER*4 II, FAC, SUM1, SUM3, SQ1
      WRITE(*, '(23HINTEGER*4 FACTORIALS:  )')
      FAC = 1
      DO 10 I = 1, 12
        II = I
        FAC = FAC * II
        IF (I .EQ. 8 .OR. I .EQ. 10 .OR. I .EQ. 12) THEN
          WRITE(*, '(I2,3H! =,I10)') I, FAC
        END IF
   10 CONTINUE
      SUM1 = 0
      SUM3 = 0
      DO 20 I = 1, 50
        II = I
        SUM1 = SUM1 + II
        SUM3 = SUM3 + II * II * II
   20 CONTINUE
      SQ1 = SUM1 * SUM1
      WRITE(*, '(6HSUM3 =,I8,6H  SQ1=,I8,8H  MATCH=,L1)')
     +      SUM3, SQ1, SUM3 .EQ. SQ1
      END
