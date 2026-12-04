package main
func pong(in chan int, out chan int, n int) {
for i := 0; i < n; i++ {
v := <-in
out <- v + 1
}
}
func main() {
a := make(chan int)
b := make(chan int)
go pong(a, b, 10)
v := 0
for i := 0; i < 10; i++ {
a <- v
v = <-b
}
println(v)
}
