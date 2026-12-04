package main

func spinner(done *bool, ch chan int) {
	spins := 0
	for !(*done) {
		spins = spins + 1
	}
	ch <- 42
}

func main() {
	done := false
	ch := make(chan int, 1)
	go spinner(&done, ch)
	acc := 0
	for i := 0; i < 200; i++ {
		acc = acc + i
	}
	done = true
	res := <-ch
	println(acc, res)
}
