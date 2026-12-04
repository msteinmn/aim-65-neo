package main
func leaf(ch chan int, v int) {
ch <- v * 3
}
func parent(ch chan int, v int) {
go leaf(ch, v+1)
ch <- v
}
func main() {
ch := make(chan int, 2)
go parent(ch, 10)
a := <-ch
b := <-ch
println(a + b)
}
