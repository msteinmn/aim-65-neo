package main
func main() {
x := 10
inc := func() int { x = x + 2; return x }
dec := func() int { x = x - 1; return x }
println(inc(), inc(), dec(), x)
}
