package main
func bump(s []int, idx int, delta int) {
s[idx] = s[idx] + delta
}
func main() {
a := [4]int{10, 20, 30, 40}
s1 := a[:]
s2 := a[:]
bump(s1, 2, 5)
s2[0] = s2[0] + s1[2]
println(a[0], a[1], a[2], a[3], len(s1))
}
