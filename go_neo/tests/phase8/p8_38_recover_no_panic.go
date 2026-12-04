package main
func safe() int {
defer func() {
if r := recover(); r != nil {
println(999)
}
}()
return 42
}
func main() {
println(safe())
}
