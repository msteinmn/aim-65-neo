package main

import (
"io"
"os"
)

func appendLine(path string, line string) bool {
f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0644)
if err != nil {
return false
}
defer f.Close()
_, err = f.WriteString(line)
return err == nil
}

func readStream(path string) {
f, err := os.Open(path)
if err != nil {
println("OPEN_ERR")
return
}
defer f.Close()
buf := make([]byte, 8)
total := 0
for {
n, err := f.Read(buf)
if n > 0 {
total = total + n
println("CHUNK:", string(buf[:n]))
}
if err == io.EOF {
break
}
if err != nil {
println("READ_ERR")
break
}
}
println("TOTAL:", total)
}

func main() {
err := os.WriteFile("TEST.TXT", []byte("HELLO "), 0644)
println("W1:", err == nil)

ok := appendLine("TEST.TXT", "GO-NEO!")
println("APP:", ok)

data, err := os.ReadFile("TEST.TXT")
println("R1:", err == nil, len(data), string(data))

readStream("TEST.TXT")

err = os.Rename("TEST.TXT", "REN.TXT")
println("REN:", err == nil)

_, err = os.ReadFile("TEST.TXT")
println("MISS:", err != nil, len(err.Error()) > 0)

err = os.Remove("REN.TXT")
println("RM:", err == nil)

err = os.Mkdir("SUBD", 0755)
println("MKDIR:", err == nil)

err = os.WriteFile("SUBD/A.TXT", []byte("IN-SUB"), 0644)
println("SUBW:", err == nil)

sub, err := os.ReadFile("SUBD/A.TXT")
println("SUBR:", err == nil, string(sub))

err = os.Remove("SUBD/A.TXT")
println("SUBRM:", err == nil)
}
