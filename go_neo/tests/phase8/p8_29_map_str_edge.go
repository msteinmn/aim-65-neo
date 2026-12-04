package main
func main() {
m := make(map[string]int)
m[""] = 77
m["a"] = 1
m["aa"] = 2
m["aaa"] = 3
delete(m, "aa")
v1, ok1 := m[""]
v2, ok2 := m["aa"]
println(len(m), v1, ok1, v2, ok2, m["aaa"])
}
