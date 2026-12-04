package main
func square(x int) int { return x * x }
func mapSum(f func(int) int, n int) int {
s := 0
for i := 1; i <= n; i++ {
s = s + f(i)
}
return s
}
func main() {
println(mapSum(square, 5))
}
