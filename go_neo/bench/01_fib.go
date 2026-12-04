package main

func fib(n int) int {
	a, b := 0, 1
	for i := 0; i < n; i++ {
		next := a + b
		a = b
		b = next
	}
	return a
}

func main() {
	println(fib(30))
}
