package main

func rfib(n int) int {
if n <= 1 {
return n
}
return rfib(n-1) + rfib(n-2)
}

func main() {
println(rfib(15))
}
