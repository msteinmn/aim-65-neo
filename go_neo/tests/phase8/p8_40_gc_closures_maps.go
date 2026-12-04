package main
func main() {
m := make(map[int]int)
for i := 0; i < 30; i++ {
k := i
f := func(x int) int { return x + k }
m[i] = f(10)
}
println(len(m), m[0], m[15], m[29])
}
