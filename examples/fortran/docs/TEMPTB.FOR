C     TEMPTB.FOR - Formatted Temperature Conversion Table
C     Demonstrates REAL*4 arithmetic, DO loops, and H/T/TR/F/E FORMAT.
      PROGRAM TEMPTB
      INTEGER IC
      REAL C, F, K
      WRITE(*, 100)
  100 FORMAT(21HTEMP CONVERSION TABLE)
      WRITE(*, 110)
  110 FORMAT(T2,7HCELSIUS,TR4,10HFAHRENHEIT,TR4,6HKELVIN,TR5,6HKELV-E)
      WRITE(*, 120)
  120 FORMAT(44H--------------------------------------------)
      DO 20 IC = -40, 100, 20
        C = REAL(IC)
        F = C * 1.8 + 32.0
        K = C + 273.15
        WRITE(*, 130) C, F, K, K
  130   FORMAT(F7.1,TR5,F7.1,TR6,F7.2,TR3,E10.3)
   20 CONTINUE
      END
