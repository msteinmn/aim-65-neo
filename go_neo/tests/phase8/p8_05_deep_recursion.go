package main
func sumDown(n int) int {
if n <= 0 {
return 0
}
return n + sumDown(n-1)
}
func main() {
println(sumDown(12))
}
