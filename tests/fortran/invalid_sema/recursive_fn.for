      PROGRAM BADREC
      INTEGER K, FACT
      K = FACT(5)
      END
      INTEGER FUNCTION FACT(N)
      INTEGER N
      FACT = N * FACT(N - 1)
      RETURN
      END
