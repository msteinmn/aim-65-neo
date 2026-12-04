package main

func makeAdder(base int) func(int) int {
count := 0
return func(x int) int {
count = count + 1
return base + x + count
}
}

func applyTwice(f func(int) int, v int) int {
return f(f(v))
}

func main() {
add10 := makeAdder(10)
add50 := makeAdder(50)
a := add10(5)
b := add10(5)
c := applyTwice(add50, 1)
println(a, b, c)
}
