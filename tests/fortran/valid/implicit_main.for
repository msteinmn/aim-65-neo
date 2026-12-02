C     ANSI F77 allows main program without explicit PROGRAM header
      INTEGER I, ISUM, MOD
      ISUM = 0
      MOD = 10
      DO 10000 I = 1, MOD
        ISUM = ISUM + I
10000 CONTINUE
      PRINT *, ISUM
      END
