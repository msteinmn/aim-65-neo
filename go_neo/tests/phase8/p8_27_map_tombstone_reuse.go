package main
func main() {
m := make(map[int]int)
for round := 0; round < 3; round++ {
for i := 0; i < 12; i++ {
m[i] = round*100 + i
}
for i := 0; i < 10; i++ {
delete(m, i)
}
}
println(len(m), m[10], m[11], m[0])
}
