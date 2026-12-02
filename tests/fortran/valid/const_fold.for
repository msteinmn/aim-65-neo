C     Tests PARAMETER constant folding, INTEGER*2, LOGICAL*2, -32768, **, SAVE
      PROGRAM CNSTFD
      INTEGER BASE, TWICE, HALF
      PARAMETER (BASE = 4, TWICE = BASE * 2 + 1, HALF = (TWICE - 1) / 2)
      INTEGER*2 VEC(TWICE), MINV, POWV, K
      LOGICAL*2 DONE
      SAVE VEC, DONE

      MINV = -32768
      POWV = 2 ** 3 ** 2
      DONE = (HALF .EQ. BASE) .NEQV. .FALSE.

      DO 10, K = 1, TWICE
        VEC(K) = K + MINV + 32767 + 1
   10 CONTINUE

      READ *, VEC(1)
      IF (DONE) PRINT *, VEC(TWICE), POWV
      END
