package main

func produce(ch chan int, n int) {
for i := 1; i <= n; i++ {
ch <- i * i
}
}

func main() {
ch := make(chan int)
go produce(ch, 10)
sum := 0
for i := 0; i < 10; i++ {
sum = sum + <-ch
}
println(sum)
}
