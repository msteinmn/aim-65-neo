package main

func worker(in <-chan int, out chan<- int) {
	for i := 0; i < 10; i++ {
		v := <-in
		out <- v + 1
	}
}

func main() {
	a, b := make(chan int), make(chan int)
	go worker(a, b)
	v := 0
	for i := 0; i < 10; i++ {
		a <- v
		v = <-b
	}
	println(v)
}
