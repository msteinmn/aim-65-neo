package main
func main() {
a := [6]int{42, 7, 19, 3, 25, 11}
s := a[:]
for i := 1; i < len(s); i++ {
key := s[i]
j := i - 1
for j >= 0 && s[j] > key {
s[j+1] = s[j]
j = j - 1
}
s[j+1] = key
}
println(s[0], s[1], s[2], s[3], s[4], s[5])
}
