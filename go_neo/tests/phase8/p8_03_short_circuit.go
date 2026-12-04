package main
func side(v int) bool {
println(v)
return v > 0
}
func main() {
a := false && side(1)
b := true || side(2)
c := true && side(3)
d := false || side(4)
println(a, b, c, d)
}
