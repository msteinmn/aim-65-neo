package main

func risky(doPanic bool) int {
res := 10
defer func() {
if r := recover(); r != nil {
println("recovered")
}
}()
defer func() {
println("defer2")
}()
defer func() {
println("defer1")
}()
if doPanic {
panic("boom")
}
return res
}

func main() {
a := risky(false)
b := risky(true)
println(a, b)
}
