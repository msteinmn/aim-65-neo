C     STATS.FOR - SD-DOS File & Internal-File Data Pipeline
      PROGRAM STATS
      REAL V(6), VAL, SUM, SUMSQ, VMIN, VMAX, MEAN, VAR, SDEV
      INTEGER I, N
      LOGICAL EX
      CHARACTER*16 LINE
      DATA V /12.5, 15.0, 18.5, 14.0, 20.0, 16.0/
      OPEN(10, FILE='DATA.TXT', STATUS='UNKNOWN')
      DO 10 I = 1, 6
        WRITE(LINE, '(F8.2)') V(I)
        WRITE(10, '(A)') LINE
   10 CONTINUE
      REWIND 10
      INQUIRE(FILE='DATA.TXT', EXIST=EX)
      N = 0
      SUM = 0.0
      SUMSQ = 0.0
   20 READ(10, '(A)', END=30) LINE
        READ(LINE, '(F8.2)') VAL
        N = N + 1
        IF (N .EQ. 1) THEN
          VMIN = VAL
          VMAX = VAL
        ELSE
          VMIN = MIN(VMIN, VAL)
          VMAX = MAX(VMAX, VAL)
        END IF
        SUM = SUM + VAL
        SUMSQ = SUMSQ + VAL * VAL
      GOTO 20
   30 CLOSE(10)
      MEAN = SUM / REAL(N)
      VAR = (SUMSQ - SUM * MEAN) / REAL(N - 1)
      SDEV = SQRT(VAR)
      OPEN(11, FILE='REPORT.TXT', STATUS='UNKNOWN')
      WRITE(11, 100) N, VMIN, VMAX, MEAN, SDEV, EX
      CLOSE(11)
      WRITE(*, 100) N, VMIN, VMAX, MEAN, SDEV, EX
  100 FORMAT(2HN=,I2,5H MIN=,F5.2,5H MAX=,F5.2,
     +       6H MEAN=,F5.2,6H SDEV=,F5.3,4H EX=,L1)
      END
