package main

func main() {
	s := []int{64, 34, 25, 12, 22, 11, 90}
	for i := 0; i < len(s); i++ {
		for j := 0; j < len(s)-i-1; j++ {
			if s[j] > s[j+1] {
				s[j], s[j+1] = s[j+1], s[j]
			}
		}
	}
	println(s[0], s[len(s)-1])
}
