package main
type Big struct {
A, B, C, D int
E, F, G, H int
I, J, K, L int
M, N, O, P int
}
func allocWorker(ch chan int) {
for i := 0; i < 120; i++ {
b := &Big{A: i, P: i + 1}
ch <- b.A + b.P
}
}
func main() {
ch := make(chan int, 2)
go allocWorker(ch)
sum := 0
for i := 0; i < 120; i++ {
b := &Big{A: i, P: 1}
sum = sum + <-ch + b.P
}
println(sum)
}
