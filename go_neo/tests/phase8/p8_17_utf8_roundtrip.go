package main
func main() {
s := "AIM-65-NEO-\xc3\xa9-\xe2\x9c\x93"
b := []byte(s)
n := len(b)
s2 := string(b)
println(len(s), n, len(s2), int(b[0]), int(b[n-1]))
}
