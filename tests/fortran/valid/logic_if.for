      PROGRAM LOGTST
      INTEGER MAT(0:2, 1:3), CUBE(2, 2, 2), I, J, SCORE
      LOGICAL OK, FLAG

      CUBE(1, 1, 1) = 7
      SCORE = 0
      DO 20 J = 1, 3
        DO 20 I = 0, 2
          MAT(I, J) = I + J
   20 SCORE = SCORE + MAT(I, J)

      OK = (SCORE .EQ. 27) .AND. .NOT. (10.LT.5)
      FLAG = OK .EQV. .TRUE.

      IF (FLAG .AND. (MAT(0, 1) .EQ. 1)) THEN
        SCORE = SCORE + CUBE(1, 1, 1)
      ELSE IF (.NOT. FLAG) THEN
        SCORE = 0
      ELSE
        SCORE = -1
      END IF

      IF (SCORE .EQ. 34) PRINT *, 'PASS'
      END
