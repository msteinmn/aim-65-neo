package main
func level3() {
defer func() { println(3) }()
panic("deep")
}
func level2() {
defer func() { println(2) }()
level3()
}
func level1() {
defer func() {
if r := recover(); r != nil {
println(1)
}
}()
level2()
}
func main() {
level1()
println(99)
}
