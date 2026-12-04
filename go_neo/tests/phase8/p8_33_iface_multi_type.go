package main
type Eval interface { Val() int }
type Const struct { N int }
func (c Const) Val() int { return c.N }
type Double struct { N int }
func (d *Double) Val() int { return d.N * 2 }
func sum2(a, b Eval) int { return a.Val() + b.Val() }
func main() {
println(sum2(Const{N: 7}, &Double{N: 9}))
}
