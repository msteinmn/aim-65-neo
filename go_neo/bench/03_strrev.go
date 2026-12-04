package main

func main() {
	s := "AIM-65 NEO 65C816"
	b := []byte(s)
	for i, j := 0, len(b)-1; i < j; i, j = i+1, j-1 {
		b[i], b[j] = b[j], b[i]
	}
	println(string(b))
}
