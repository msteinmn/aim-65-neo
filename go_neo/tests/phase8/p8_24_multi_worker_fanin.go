package main
func work(ch chan int, base int) {
for i := 0; i < 5; i++ {
ch <- base + i
}
}
func main() {
ch := make(chan int, 4)
go work(ch, 10)
go work(ch, 20)
go work(ch, 30)
go work(ch, 40)
sum := 0
for i := 0; i < 20; i++ {
sum = sum + <-ch
}
println(sum)
}
