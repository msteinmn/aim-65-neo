package main

type Vec2 struct {
	X, Y float32
}

func scale(v *Vec2, f float32) {
	v.X = v.X * f
	v.Y = v.Y * f
}

func main() {
	v := Vec2{X: 3.0, Y: 4.0}
	scale(&v, 2.5)
	println(int(v.X), int(v.Y))
}
