package main

type Shape interface {
Area() int
Scale(k int) int
}

type Rect struct {
W, H int
}

func (r *Rect) Area() int {
return r.W * r.H
}

func (r *Rect) Scale(k int) int {
return (r.W * k) * (r.H * k)
}

type Square struct {
S int
}

func (sq Square) Area() int {
return sq.S * sq.S
}

func (sq Square) Scale(k int) int {
return (sq.S * k) * (sq.S * k)
}

func measure(sh Shape) int {
if r, ok := sh.(*Rect); ok {
return sh.Area() + r.W
}
return sh.Area() + sh.Scale(2)
}

func main() {
r := &Rect{W: 3, H: 4}
sq := Square{S: 5}
println(measure(r), measure(sq))
}
