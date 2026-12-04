package main
func sqrtApprox(x float32) float32 {
g := x
for i := 0; i < 8; i++ {
g = (g + x/g) * float32(0.5)
}
return g
}
func main() {
r := sqrtApprox(float32(25.0))
println(int(r * float32(1000)))
}
