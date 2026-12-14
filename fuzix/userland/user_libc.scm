(define memories
  '(
    (memory DirectPage (address (#x000600 . #x0006ff)) (type ram)
      (section (registers ztiny)))

    (memory UserSpace (address (#x000110 . #x00efff)) (type ram)
      (section (entry #x000110) code cdata switch data)
      (section zdata bss zbss common))

    (base-address _DirectPageStart DirectPage 0)
  ))
