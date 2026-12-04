package main
func main() {
s := 0
for i := 1; i <= 10; i++ {
for j := 1; j <= 10; j++ {
if (i+j)%3 == 0 {
continue
}
s = s + i*j
}
}
println(s)
}
