package main
func outer(a int) func(int) func(int) int {
return func(b int) func(int) int {
return func(c int) int {
return a*100 + b*10 + c
}
}
}
func main() {
f := outer(3)(4)
println(f(5), f(9))
}
