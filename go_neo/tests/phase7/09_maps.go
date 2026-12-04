package main

func main() {
m := make(map[int]int)
for i := 0; i < 20; i++ {
m[i] = i * i
}
m[5] = 999
delete(m, 3)
v5, ok5 := m[5]
v3, ok3 := m[3]

sm := make(map[string]int)
sm["alpha"] = 10
sm["beta"] = 20
sm["gamma"] = 30
sm["beta"] = sm["beta"] + 5
println(len(m), v5, ok5, v3, ok3, sm["alpha"]+sm["beta"]+sm["gamma"], sm["missing"])
}
