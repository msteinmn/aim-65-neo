package main
type Pair struct { A, B int }
func swapCopy(p Pair) Pair {
return Pair{A: p.B, B: p.A}
}
func main() {
p1 := Pair{A: 11, B: 22}
p2 := swapCopy(p1)
println(p1.A, p1.B, p2.A, p2.B)
}
