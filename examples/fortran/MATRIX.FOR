C     3X3 INTEGER MATRIX MULTIPLY - AIM-65 NEO FOR-NEO SAMPLE
      PROGRAM MATRIX
      INTEGER A(3, 3), B(3, 3), C(3, 3)
      INTEGER I, TRACE

      A(1,1) = 1
      A(1,2) = 2
      A(1,3) = 3
      A(2,1) = 4
      A(2,2) = 5
      A(2,3) = 6
      A(3,1) = 7
      A(3,2) = 8
      A(3,3) = 9

      B(1,1) = 1
      B(1,2) = 0
      B(1,3) = 2
      B(2,1) = 0
      B(2,2) = 1
      B(2,3) = 1
      B(3,1) = 2
      B(3,2) = 1
      B(3,3) = 0

      CALL MATMUL(A, B, C)

      DO 10 I = 1, 3
         PRINT *, 'ROW', I, ':', C(I,1), C(I,2), C(I,3)
   10 CONTINUE

      TRACE = C(1,1) + C(2,2) + C(3,3)
      PRINT *, 'TRACE =', TRACE
      END

      SUBROUTINE MATMUL(A, B, C)
      INTEGER A(3, 3), B(3, 3), C(3, 3)
      INTEGER I, J, K, S
      DO 20 I = 1, 3
         DO 20 J = 1, 3
            S = 0
            DO 15 K = 1, 3
               S = S + A(I, K) * B(K, J)
   15       CONTINUE
            C(I, J) = S
   20 CONTINUE
      RETURN
      END
