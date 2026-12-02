C     PRIME SIEVE BENCHMARK (CLASSIC FIXED-FORM + COL 73-80 SEQ NUMS)  00000010
      PROGRAM SIEVE                                                     00000020
      PARAMETER (MAXN = 100)                                            00000030
      INTEGER FLAGS(MAXN), I, J, K, COUNT                               00000040
      COUNT = 0                                                         00000050
      DO 10 I = 2, MAXN                                                 00000060
         FLAGS(I) = 1                                                   00000070
   10 CONTINUE                                                          00000080
      DO 30 I = 2, MAXN                                                 00000090
         IF (FLAGS(I) .EQ. 1) THEN                                      00000100
            COUNT = COUNT + 1                                           00000110
            K = I + I                                                   00000120
            DO 20 J = K, MAXN, I                                        00000130
               FLAGS(J) = 0                                             00000140
   20       CONTINUE                                                    00000150
         ENDIF                                                          00000160
   30 CONTINUE                                                          00000170
      PRINT *, 'PRIMES UP TO 100 =',                                    00000180
     +         COUNT                                                    00000190
      STOP                                                              00000200
      END                                                               00000210
