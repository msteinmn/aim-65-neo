package main
func sender(ch chan int) {
for i := 1; i <= 25; i++ {
ch <- i
}
}
func main() {
ch := make(chan int, 3)
go sender(ch)
sum := 0
for i := 0; i < 25; i++ {
sum = sum + <-ch
}
println(sum)
}
