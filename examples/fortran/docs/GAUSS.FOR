C     GAUSS.FOR - 4x4 Linear System Solver (Ax = b)
C     Gaussian elimination with partial pivoting and residual check.
      PROGRAM GAUSS
      REAL A(4,4), A0(4,4), B(4), B0(4), X(4)
      REAL SUM, RES, MAXRES
      INTEGER I, J
      A(1,1) =  1.0
      A(1,2) =  2.0
      A(1,3) = -1.0
      A(1,4) =  1.0
      B(1)   =  9.0
      A(2,1) =  4.0
      A(2,2) = -1.0
      A(2,3) =  2.0
      A(2,4) =  1.0
      B(2)   =  3.0
      A(3,1) =  2.0
      A(3,2) =  3.0
      A(3,3) =  1.0
      A(3,4) = -2.0
      B(3)   =  1.0
      A(4,1) = -1.0
      A(4,2) =  1.0
      A(4,3) =  4.0
      A(4,4) =  2.0
      B(4)   =  3.0
      DO 20 I = 1, 4
        B0(I) = B(I)
        DO 10 J = 1, 4
          A0(I,J) = A(I,J)
   10   CONTINUE
   20 CONTINUE
      CALL SOLVE(A, B, X)
      WRITE(*, '(24HGAUSSIAN ELIMINATION 4X4)')
      DO 30 I = 1, 4
        WRITE(*, 100) I, X(I)
   30 CONTINUE
  100 FORMAT('X(',I1,') = ',F7.3)
      MAXRES = 0.0
      DO 50 I = 1, 4
        SUM = 0.0
        DO 40 J = 1, 4
          SUM = SUM + A0(I,J) * X(J)
   40   CONTINUE
        RES = ABS(SUM - B0(I))
        MAXRES = MAX(MAXRES, RES)
   50 CONTINUE
      WRITE(*, '(7HMAXRES=,E10.3,5H  OK=,L1)')
     +      MAXRES, MAXRES .LT. 0.001
      END
      SUBROUTINE SOLVE(A, B, X)
      REAL A(4,4), B(4), X(4), MAXV, TMP, FAC, SUM
      INTEGER I, J, K, PIV
      DO 60 K = 1, 3
        PIV = K
        MAXV = ABS(A(K,K))
        DO 10 I = K + 1, 4
          IF (ABS(A(I,K)) .GT. MAXV) THEN
            MAXV = ABS(A(I,K))
            PIV = I
          END IF
   10   CONTINUE
        IF (PIV .NE. K) THEN
          DO 20 J = K, 4
            TMP = A(K,J)
            A(K,J) = A(PIV,J)
            A(PIV,J) = TMP
   20     CONTINUE
          TMP = B(K)
          B(K) = B(PIV)
          B(PIV) = TMP
        END IF
        DO 50 I = K + 1, 4
          FAC = A(I,K) / A(K,K)
          DO 40 J = K, 4
            A(I,J) = A(I,J) - FAC * A(K,J)
   40     CONTINUE
          B(I) = B(I) - FAC * B(K)
   50   CONTINUE
   60 CONTINUE
      DO 80 I = 4, 1, -1
        SUM = B(I)
        DO 70 J = I + 1, 4
          SUM = SUM - A(I,J) * X(J)
   70   CONTINUE
        X(I) = SUM / A(I,I)
   80 CONTINUE
      RETURN
      END
