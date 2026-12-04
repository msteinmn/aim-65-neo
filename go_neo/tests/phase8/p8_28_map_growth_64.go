package main
func main() {
m := make(map[int]int)
for i := 0; i < 50; i++ {
m[i*3] = i + 1
}
sum := 0
for i := 0; i < 50; i++ {
sum = sum + m[i*3]
}
println(len(m), sum)
}
