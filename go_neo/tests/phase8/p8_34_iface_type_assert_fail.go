package main
type A struct { X int }
type B struct { Y int }
func check(v interface{}) int {
if a, ok := v.(*A); ok {
return a.X + 100
}
if b, ok := v.(*B); ok {
return b.Y + 200
}
return -1
}
func main() {
println(check(&A{X: 5}), check(&B{Y: 8}))
}
