package main

type Block struct {
A, B, C, D int
E, F, G, H int
I, J, K, L int
M, N, O, P int
}

func makeBlock(v int) *Block {
b := Block{A: v, P: v + 7}
return &b
}

func main() {
sum := 0
for i := 0; i < 600; i++ {
blk := makeBlock(i)
sum = sum + blk.A + blk.P
}
println(sum)
}
