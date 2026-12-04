package main

func classify(x int) int {
if x < 0 {
return -1
} else if x == 0 {
return 0
}
return 1
}

func main() {
println(classify(-42), classify(0), classify(99))
}
