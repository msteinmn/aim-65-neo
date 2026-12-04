package main
func main() {
s := "hello"
b := []byte(s)
b[0] = 'H'
b[4] = 'O'
s2 := string(b)
println(s, s2)
}
