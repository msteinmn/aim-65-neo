package main
func gen(out chan int, n int) {
for i := 1; i <= n; i++ {
out <- i
}
}
func double(in chan int, out chan int, n int) {
for i := 0; i < n; i++ {
out <- (<-in) * 2
}
}
func main() {
c1 := make(chan int, 2)
c2 := make(chan int, 2)
go gen(c1, 8)
go double(c1, c2, 8)
sum := 0
for i := 0; i < 8; i++ {
sum = sum + <-c2
}
println(sum)
}
