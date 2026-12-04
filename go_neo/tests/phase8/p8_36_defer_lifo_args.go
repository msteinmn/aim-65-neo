package main
func logVal(v int) { println(v) }
func main() {
x := 1
defer logVal(x)
x = 2
defer logVal(x)
x = 3
defer logVal(x)
println(0)
}
