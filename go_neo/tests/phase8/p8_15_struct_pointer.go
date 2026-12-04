package main
type Vec2 struct { X, Y int }
func addVec(dst *Vec2, dx, dy int) {
dst.X = dst.X + dx
dst.Y = dst.Y + dy
}
func main() {
v := &Vec2{X: 3, Y: 4}
addVec(v, 10, -2)
println(v.X, v.Y, v.X*v.Y)
}
