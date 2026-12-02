C     NUMINT.FOR - Simpson Integration & Newton-Raphson Root Finder
      PROGRAM NUMINT
      REAL H, X, SIMP, FX, DFX, NR, ERR, FPOLY, FCUB, DFCUB
      INTEGER I
      H = 4.0 / 20.0
      SIMP = FPOLY(0.0) + FPOLY(4.0)
      DO 10 I = 1, 19
        X = REAL(I) * H
        IF (MOD(I, 2) .EQ. 1) THEN
          SIMP = SIMP + 4.0 * FPOLY(X)
        ELSE
          SIMP = SIMP + 2.0 * FPOLY(X)
        END IF
   10 CONTINUE
      SIMP = SIMP * H / 3.0
      WRITE(*, 100) SIMP
  100 FORMAT('SIMPSON(0..4)=',F8.4)
      WRITE(*, '(26HNEWTON ROOT OF X^3-2X-5=0:)')
      X = 2.0
      DO 20 I = 1, 5
        FX = FCUB(X)
        DFX = DFCUB(X)
        X = X - FX / DFX
        WRITE(*, 110) I, X, FCUB(X)
   20 CONTINUE
  110 FORMAT('IT=',I1,'  X=',F9.6,'  F(X)=',E11.4)
      NR = 1.5
      DO 30 I = 1, 6
        NR = 0.5 * (NR + 2.0 / NR)
   30 CONTINUE
      ERR = ABS(NR - SQRT(2.0))
      WRITE(*, 120) NR, ERR, ERR .LT. 0.0001
  120 FORMAT('SQRT(2)=',F8.6,'  ERR=',E10.3,'  OK=',L1)
      END
      REAL FUNCTION FPOLY(X)
      REAL X
      FPOLY = 3.0 * X * X + 2.0 * X + 1.0
      RETURN
      END
      REAL FUNCTION FCUB(X)
      REAL X
      FCUB = X * X * X - 2.0 * X - 5.0
      RETURN
      END
      REAL FUNCTION DFCUB(X)
      REAL X
      DFCUB = 3.0 * X * X - 2.0
      RETURN
      END
