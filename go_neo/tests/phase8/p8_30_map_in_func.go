package main
func inc(m map[int]int, k int) {
m[k] = m[k] + 1
}
func main() {
m := make(map[int]int)
inc(m, 5)
inc(m, 5)
inc(m, 9)
println(len(m), m[5], m[9])
}
