package main
func inner() int {
defer func() {
if r := recover(); r != nil {
println(11)
}
}()
panic("inner")
}
func outer() int {
defer func() {
if r := recover(); r != nil {
println(22)
}
}()
a := inner()
println(a)
panic("outer")
}
func main() {
b := outer()
println(b, 33)
}
