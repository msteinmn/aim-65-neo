package main

func worker(ch chan int, start int, count int) {
for i := 0; i < count; i++ {
ch <- start + i
}
}

func main() {
ch := make(chan int, 4)
go worker(ch, 1, 10)
go worker(ch, 101, 10)
sum := 0
for i := 0; i < 20; i++ {
sum = sum + <-ch
}
println(sum)
}
