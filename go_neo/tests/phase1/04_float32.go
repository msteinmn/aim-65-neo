package main

func main() {
var a float32 = 3.5
var b float32 = 2.0
c := (a + b) * (a - b) / b
println(int(c * 100.0))
println(a > b, a == b, -a < 0.0)
}
