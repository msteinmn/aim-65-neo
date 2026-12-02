C     SIEVE OF ERATOSTHENES - AIM-65 NEO FOR-NEO SAMPLE
      PROGRAM SIEVE
      INTEGER NMAX, I, J, COUNT
      PARAMETER (NMAX = 100)
      LOGICAL PRIME(100)

      DO 10 I = 2, NMAX
         PRIME(I) = .TRUE.
   10 CONTINUE

      DO 30 I = 2, 10
         IF (PRIME(I)) THEN
            DO 20 J = I * I, NMAX, I
               PRIME(J) = .FALSE.
   20       CONTINUE
         ENDIF
   30 CONTINUE

      COUNT = 0
      DO 40 I = 2, NMAX
         IF (PRIME(I)) THEN
            COUNT = COUNT + 1
         ENDIF
   40 CONTINUE

      PRINT *, 'PRIMES UP TO 100 =', COUNT
      END
