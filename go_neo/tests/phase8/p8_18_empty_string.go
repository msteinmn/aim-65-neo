package main
func main() {
s := ""
b := []byte(s)
s2 := string(b)
println(len(s), len(b), len(s2))
}
