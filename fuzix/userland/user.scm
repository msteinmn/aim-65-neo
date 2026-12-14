(define memories
  '(
    (memory DirectPage (address (#x000600 . #x0006ff)) (type ram)
      (section (registers ztiny)))

    (memory UserImage (address (#x000110 . #x000fff)) (type ram)
      (section (entry #x000110) code cdata switch data idata data_init_table))

    (memory UserBSS (address (#x001000 . #x0017ff)) (type ram)
      (section zdata bss zbss common))

    (base-address _DirectPageStart DirectPage 0)
  ))
