C     TRIG.FOR - Pure-Fortran REAL*4 SIN, COS, EXP Mini-Library
      PROGRAM TRIG
      REAL PI, S0, C0, S30, C60, S1, C1, PYTH, E0, E1, EM1, E2
      REAL FSIN, FCOS, FEXP
      DATA PI /3.1415927/
      S0 = FSIN(0.0)
      C0 = FCOS(0.0)
      S30 = FSIN(PI / 6.0)
      C60 = FCOS(PI / 3.0)
      S1 = FSIN(1.0)
      C1 = FCOS(1.0)
      PYTH = S1 * S1 + C1 * C1
      E0 = FEXP(0.0)
      E1 = FEXP(1.0)
      EM1 = FEXP(-1.0)
      E2 = FEXP(2.0)
      WRITE(*, 100) S0, C0
      WRITE(*, 110) S30, C60
      WRITE(*, 120) PYTH
      WRITE(*, 130) E0, E1
      WRITE(*, 140) EM1, E2
  100 FORMAT('SIN(0)=',F6.4,' COS(0)=',F6.4)
  110 FORMAT('SIN(PI/6)=',F6.4,' COS(PI/3)=',F6.4)
  120 FORMAT('SIN^2+COS^2 (1) =',F7.4)
  130 FORMAT('EXP(0)=',F6.4,' EXP(1)=',F6.4)
  140 FORMAT('EXP(-1)=',F6.4,' EXP(2)=',F6.4)
      END
      REAL FUNCTION FSIN(X)
      REAL X, T, T2, PI, HALFPI, TWOPI
      DATA PI /3.1415927/
      DATA HALFPI /1.5707963/
      DATA TWOPI /6.2831853/
      T = AMOD(X, TWOPI)
      IF (T .GT. PI) T = T - TWOPI
      IF (T .LT. -PI) T = T + TWOPI
      IF (T .GT. HALFPI) T = PI - T
      IF (T .LT. -HALFPI) T = -PI - T
      T2 = T * T
      FSIN = T * (1.0 - T2 * (0.16666667 - T2 * (0.0083333338
     +     - T2 * (0.00019841270 - T2 * (2.7557319E-6
     +     - T2 * 2.5052108E-8)))))
      RETURN
      END
      REAL FUNCTION FCOS(X)
      REAL X, HALFPI, FSIN
      DATA HALFPI /1.5707963/
      FCOS = FSIN(X + HALFPI)
      RETURN
      END
      REAL FUNCTION FEXP(X)
      REAL X, LN2, R, RES
      INTEGER K
      DATA LN2 /0.69314718/
      K = NINT(X / LN2)
      R = X - REAL(K) * LN2
      RES = 1.0 + R * (1.0 + R * (0.5 + R * (0.16666667
     +    + R * (0.041666668 + R * (0.0083333338
     +    + R * (0.0013888889 + R * 0.00019841270))))))
      FEXP = RES * (2.0 ** K)
      RETURN
      END
