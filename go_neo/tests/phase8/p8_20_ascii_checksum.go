package main
func main() {
b := []byte("65C816-GOZ-VM")
sum := 0
for i := 0; i < len(b); i++ {
sum = sum + int(b[i])*(i+1)
}
println(sum)
}
