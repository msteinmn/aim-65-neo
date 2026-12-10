package main

import (
"flag"
"fmt"
"log"
"os"
"strings"
)

func main() {
outPath := flag.String("o", "", "output .goz file")
disasm := flag.Bool("disasm", false, "disassemble .goz module")
run := flag.Bool("run", false, "execute in Go Reference VM")
flag.Parse()

if flag.NArg() < 1 {
log.Fatalf("usage: gozc [-o out.goz] [-disasm] [-run] <file.go | file.goz>")
}
inPath := flag.Arg(0)

var mod *GozModule
var err error
if strings.HasSuffix(strings.ToLower(inPath), ".goz") {
raw, err := os.ReadFile(inPath)
if err != nil {
log.Fatal(err)
}
mod, err = DeserializeGoz(raw)
if err != nil {
log.Fatal(err)
}
} else {
mod, err = CompileFile(inPath)
if err != nil {
log.Fatal(err)
}
if *outPath != "" {
raw, err := mod.Serialize()
if err != nil {
log.Fatal(err)
}
if err := os.WriteFile(*outPath, raw, 0644); err != nil {
log.Fatal(err)
}
}
}

if *disasm {
fmt.Print(mod.Disasm())
}
if *run {
if err := RunRefVM(mod, os.Stdout); err != nil {
log.Fatal(err)
}
}
}
