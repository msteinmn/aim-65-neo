C     FACTORIALS, GCD, AND LCM - AIM-65 NEO FOR-NEO SAMPLE
      PROGRAM FACT
      INTEGER N, F, G, L
      INTEGER IGCD, ILCM

      F = 1
      DO 10 N = 1, 7
         F = F * N
         PRINT *, N, '! =', F
   10 CONTINUE

      G = IGCD(48, 18)
      L = ILCM(12, 18)
      PRINT *, 'GCD(48,18) =', G, ', LCM(12,18) =', L
      END

      INTEGER FUNCTION IGCD(IA, IB)
      INTEGER IA, IB, A, B, R
      A = IABS(IA)
      B = IABS(IB)
   20 IF (B .EQ. 0) GOTO 30
      R = MOD(A, B)
      A = B
      B = R
      GOTO 20
   30 IGCD = A
      RETURN
      END

      INTEGER FUNCTION ILCM(IA, IB)
      INTEGER IA, IB, G
      INTEGER IGCD
      G = IGCD(IA, IB)
      IF (G .EQ. 0) THEN
         ILCM = 0
      ELSE
         ILCM = (IABS(IA) / G) * IABS(IB)
      ENDIF
      RETURN
      END
