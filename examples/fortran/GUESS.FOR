C     NUMBER GUESSING GAME - AIM-65 NEO FOR-NEO SAMPLE
      PROGRAM GUESS
      INTEGER ISEED, ITARG, IG, ITRY

      PRINT *, 'ENTER SEED (1-500):'
      READ *, ISEED
      ISEED = MOD(IABS(ISEED), 500)
      ITARG = MOD(ISEED * 37 + 13, 100) + 1
      ITRY = 0

   10 PRINT *, 'GUESS (1-100):'
      READ *, IG
      ITRY = ITRY + 1
      IF (IG .LT. ITARG) THEN
         PRINT *, 'TOO LOW'
         GOTO 10
      ELSE IF (IG .GT. ITARG) THEN
         PRINT *, 'TOO HIGH'
         GOTO 10
      ELSE
         PRINT *, 'CORRECT IN', ITRY, ' TRIES!'
      ENDIF
      END
