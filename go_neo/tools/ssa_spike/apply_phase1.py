#!/usr/bin/env python3
"""
Phase 1 Patch: gozc compiler v1 (.GOZ emitter + disassembler + Go Reference VM)
               and 2-way differential test harness.
Usage: python3 apply_phase1.py
"""

from pathlib import Path

ROOT = Path("go_neo")

FILES = {
    "gozc/go.mod": r"""module gozc

go 1.22

require golang.org/x/tools v0.28.0
""",
    "gozc/isa.go": r"""package main

import (
"bytes"
"encoding/binary"
"fmt"
"math"
)

const (
OpHalt       uint8 = 0x00
OpLoadI16    uint8 = 0x01 // [op][Ra][lo][hi] (sign-extended to int32)
OpLoadConst  uint8 = 0x02 // [op][Ra][cid_lo][cid_hi]
OpMov32      uint8 = 0x03 // [op][Ra][Rb]
OpJmp        uint8 = 0x10 // [op][t_lo][t_hi]
OpJz         uint8 = 0x11 // [op][Ra][t_lo][t_hi]
OpJnz        uint8 = 0x12 // [op][Ra][t_lo][t_hi]
OpAddI32     uint8 = 0x20 // [op][Ra][Rb][Rc]
OpSubI32     uint8 = 0x21
OpMulI32     uint8 = 0x22
OpDivI32     uint8 = 0x23
OpModI32     uint8 = 0x24
OpNegI32     uint8 = 0x25 // [op][Ra][Rb]
OpCmpLtI32   uint8 = 0x26 // [op][Ra][Rb][Rc]
OpCmpLeI32   uint8 = 0x27
OpCmpEqI32   uint8 = 0x28
OpCmpNeI32   uint8 = 0x29
OpCmpGtI32   uint8 = 0x2A
OpCmpGeI32   uint8 = 0x2B
OpAddF32     uint8 = 0x30 // [op][Ra][Rb][Rc]
OpSubF32     uint8 = 0x31
OpMulF32     uint8 = 0x32
OpDivF32     uint8 = 0x33
OpNegF32     uint8 = 0x34 // [op][Ra][Rb]
OpCmpLtF32   uint8 = 0x35
OpCmpLeF32   uint8 = 0x36
OpCmpEqF32   uint8 = 0x37
OpCmpNeF32   uint8 = 0x38
OpCmpGtF32   uint8 = 0x39
OpCmpGeF32   uint8 = 0x3A
OpI32ToF32   uint8 = 0x3B // [op][Ra][Rb]
OpF32ToI32   uint8 = 0x3C // [op][Ra][Rb]
OpCall       uint8 = 0x40 // [op][dstSlot][fid_lo][fid_hi][argc][arg0...]
OpRet        uint8 = 0x41 // [op][Ra] (0 = void)
OpPrintI32   uint8 = 0x50 // [op][Ra]
OpPrintF32   uint8 = 0x51 // [op][Ra]
OpPrintBool  uint8 = 0x52 // [op][Ra]
OpPrintSpace uint8 = 0x53 // [op]
OpPrintNL    uint8 = 0x54 // [op]
)

const (
TagInt32   uint8 = 0x01
TagString  uint8 = 0x02
TagType    uint8 = 0x03
TagFloat32 uint8 = 0x04
)

type ConstEntry struct {
Tag     uint8
Payload []byte
}

type FuncEntry struct {
CodeOffset  uint16
FrameBytes  uint8
ParamCount  uint8
PtrMask     uint64
NameConstID uint16
Reserved    uint16
}

type GozModule struct {
EntryFuncID uint16
Consts      []ConstEntry
Funcs       []FuncEntry
Bytecode    []byte
}

func (m *GozModule) Serialize() ([]byte, error) {
var cpool bytes.Buffer
for _, c := range m.Consts {
cpool.WriteByte(c.Tag)
_ = binary.Write(&cpool, binary.LittleEndian, uint16(len(c.Payload)))
cpool.Write(c.Payload)
}

const headerSize = 32
constPoolOff := uint16(headerSize)
constPoolSize := uint16(cpool.Len())
funcTableOff := constPoolOff + constPoolSize
funcTableSize := uint16(len(m.Funcs) * 16)
bytecodeOff := funcTableOff + funcTableSize
bytecodeSize := uint16(len(m.Bytecode))

var out bytes.Buffer
out.Write([]byte{'G', 'O', 'Z', 0})
_ = binary.Write(&out, binary.LittleEndian, uint16(1))
_ = binary.Write(&out, binary.LittleEndian, m.EntryFuncID)
_ = binary.Write(&out, binary.LittleEndian, constPoolOff)
_ = binary.Write(&out, binary.LittleEndian, constPoolSize)
_ = binary.Write(&out, binary.LittleEndian, funcTableOff)
_ = binary.Write(&out, binary.LittleEndian, uint16(len(m.Funcs)))
_ = binary.Write(&out, binary.LittleEndian, bytecodeOff)
_ = binary.Write(&out, binary.LittleEndian, bytecodeSize)
out.Write(make([]byte, 12)) // reserved

out.Write(cpool.Bytes())
for _, f := range m.Funcs {
_ = binary.Write(&out, binary.LittleEndian, f)
}
out.Write(m.Bytecode)
return out.Bytes(), nil
}

func DeserializeGoz(data []byte) (*GozModule, error) {
if len(data) < 32 || string(data[0:4]) != "GOZ\x00" {
return nil, fmt.Errorf("invalid GOZ magic or truncated header")
}
r := bytes.NewReader(data[4:])
var ver, entry, cpOff, cpSize, ftOff, ftCount, bcOff, bcSize uint16
_ = binary.Read(r, binary.LittleEndian, &ver)
_ = binary.Read(r, binary.LittleEndian, &entry)
_ = binary.Read(r, binary.LittleEndian, &cpOff)
_ = binary.Read(r, binary.LittleEndian, &cpSize)
_ = binary.Read(r, binary.LittleEndian, &ftOff)
_ = binary.Read(r, binary.LittleEndian, &ftCount)
_ = binary.Read(r, binary.LittleEndian, &bcOff)
_ = binary.Read(r, binary.LittleEndian, &bcSize)

m := &GozModule{EntryFuncID: entry}

// Parse constant pool
cp := data[cpOff : cpOff+cpSize]
for i := 0; i < len(cp); {
tag := cp[i]
ln := binary.LittleEndian.Uint16(cp[i+1 : i+3])
payload := make([]byte, ln)
copy(payload, cp[i+3:i+3+int(ln)])
m.Consts = append(m.Consts, ConstEntry{Tag: tag, Payload: payload})
i += 3 + int(ln)
}

// Parse function table
ftReader := bytes.NewReader(data[ftOff : ftOff+ftCount*16])
m.Funcs = make([]FuncEntry, ftCount)
for i := 0; i < int(ftCount); i++ {
_ = binary.Read(ftReader, binary.LittleEndian, &m.Funcs[i])
}

m.Bytecode = make([]byte, bcSize)
copy(m.Bytecode, data[bcOff:bcOff+bcSize])
return m, nil
}

func (m *GozModule) ConstString(id uint16) string {
if int(id) < len(m.Consts) && m.Consts[id].Tag == TagString {
return string(m.Consts[id].Payload)
}
return fmt.Sprintf("const#%d", id)
}

func (m *GozModule) Disasm() string {
var b bytes.Buffer
fmt.Fprintf(&b, "=== GOZ v1 (entry=%d, consts=%d, funcs=%d, code=%d bytes) ===\n",
m.EntryFuncID, len(m.Consts), len(m.Funcs), len(m.Bytecode))

fmt.Fprintf(&b, "\nConstants:\n")
for i, c := range m.Consts {
switch c.Tag {
case TagInt32:
v := int32(binary.LittleEndian.Uint32(c.Payload))
fmt.Fprintf(&b, "  [%d] INT32   %d\n", i, v)
case TagFloat32:
v := math.Float32frombits(binary.LittleEndian.Uint32(c.Payload))
fmt.Fprintf(&b, "  [%d] FLOAT32 %g\n", i, v)
case TagString:
fmt.Fprintf(&b, "  [%d] STRING  %q\n", i, string(c.Payload))
}
}

fmt.Fprintf(&b, "\nFunctions:\n")
for i, f := range m.Funcs {
fmt.Fprintf(&b, "  [%d] %-16s off=$%04X frame=%dB params=%d ptrMask=0x%016X\n",
i, m.ConstString(f.NameConstID), f.CodeOffset, f.FrameBytes, f.ParamCount, f.PtrMask)
}

fmt.Fprintf(&b, "\nBytecode:\n")
code := m.Bytecode
for ip := 0; ip < len(code); {
op := code[ip]
fmt.Fprintf(&b, "  $%04X: ", ip)
switch op {
case OpHalt:
fmt.Fprintf(&b, "HALT\n")
ip++
case OpLoadI16:
v := int16(binary.LittleEndian.Uint16(code[ip+2 : ip+4]))
fmt.Fprintf(&b, "LOAD_I16  $%02X, %d\n", code[ip+1], v)
ip += 4
case OpLoadConst:
cid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
fmt.Fprintf(&b, "LOAD_CONST $%02X, #%d\n", code[ip+1], cid)
ip += 4
case OpMov32:
fmt.Fprintf(&b, "MOV32     $%02X, $%02X\n", code[ip+1], code[ip+2])
ip += 3
case OpJmp:
t := binary.LittleEndian.Uint16(code[ip+1 : ip+3])
fmt.Fprintf(&b, "JMP       $%04X\n", t)
ip += 3
case OpJz:
t := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
fmt.Fprintf(&b, "JZ        $%02X, $%04X\n", code[ip+1], t)
ip += 4
case OpJnz:
t := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
fmt.Fprintf(&b, "JNZ       $%02X, $%04X\n", code[ip+1], t)
ip += 4
case OpAddI32, OpSubI32, OpMulI32, OpDivI32, OpModI32,
OpCmpLtI32, OpCmpLeI32, OpCmpEqI32, OpCmpNeI32, OpCmpGtI32, OpCmpGeI32,
OpAddF32, OpSubF32, OpMulF32, OpDivF32,
OpCmpLtF32, OpCmpLeF32, OpCmpEqF32, OpCmpNeF32, OpCmpGtF32, OpCmpGeF32:
fmt.Fprintf(&b, "OP_%02X     $%02X, $%02X, $%02X\n", op, code[ip+1], code[ip+2], code[ip+3])
ip += 4
case OpNegI32, OpNegF32, OpI32ToF32, OpF32ToI32:
fmt.Fprintf(&b, "UNOP_%02X   $%02X, $%02X\n", op, code[ip+1], code[ip+2])
ip += 3
case OpCall:
dst := code[ip+1]
fid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
argc := int(code[ip+4])
fmt.Fprintf(&b, "CALL      dst=$%02X func=%d(%s) args=%v\n",
dst, fid, m.ConstString(m.Funcs[fid].NameConstID), code[ip+5:ip+5+argc])
ip += 5 + argc
case OpRet:
fmt.Fprintf(&b, "RET       $%02X\n", code[ip+1])
ip += 2
case OpPrintI32:
fmt.Fprintf(&b, "PRINT_I32 $%02X\n", code[ip+1])
ip += 2
case OpPrintF32:
fmt.Fprintf(&b, "PRINT_F32 $%02X\n", code[ip+1])
ip += 2
case OpPrintBool:
fmt.Fprintf(&b, "PRINT_BOOL $%02X\n", code[ip+1])
ip += 2
case OpPrintSpace:
fmt.Fprintf(&b, "PRINT_SPACE\n")
ip++
case OpPrintNL:
fmt.Fprintf(&b, "PRINT_NL\n")
ip++
default:
fmt.Fprintf(&b, "UNKNOWN($%02X)\n", op)
ip++
}
}
return b.String()
}
""",
    "gozc/compiler.go": r"""package main

import (
"encoding/binary"
"fmt"
"go/constant"
"go/token"
"go/types"
"math"
"sort"

"golang.org/x/tools/go/packages"
"golang.org/x/tools/go/ssa"
"golang.org/x/tools/go/ssa/ssautil"
)

type compiler struct {
mod       *GozModule
funcIDs   map[*ssa.Function]uint16
strConsts map[string]uint16
i32Consts map[int32]uint16
f32Consts map[uint32]uint16
}

func CompileFile(path string) (*GozModule, error) {
cfg := &packages.Config{
Mode: packages.NeedName | packages.NeedFiles | packages.NeedSyntax |
packages.NeedTypes | packages.NeedTypesInfo | packages.NeedDeps,
}
pkgs, err := packages.Load(cfg, path)
if err != nil {
return nil, err
}
if packages.PrintErrors(pkgs) > 0 {
return nil, fmt.Errorf("type-check errors in %s", path)
}

prog, ssaPkgs := ssautil.AllPackages(pkgs, ssa.SanityCheckFunctions)
prog.Build()
mainPkg := ssaPkgs[0]

c := &compiler{
mod:       &GozModule{},
funcIDs:   make(map[*ssa.Function]uint16),
strConsts: make(map[string]uint16),
i32Consts: make(map[int32]uint16),
f32Consts: make(map[uint32]uint16),
}

// Collect functions deterministically (skip synthetic init)
var names []string
for name, mem := range mainPkg.Members {
if fn, ok := mem.(*ssa.Function); ok && fn.Blocks != nil && name != "init" {
names = append(names, name)
}
}
sort.Strings(names)

var funcs []*ssa.Function
for _, name := range names {
fn := mainPkg.Members[name].(*ssa.Function)
id := uint16(len(funcs))
c.funcIDs[fn] = id
funcs = append(funcs, fn)
c.mod.Funcs = append(c.mod.Funcs, FuncEntry{
ParamCount:  uint8(len(fn.Params)),
NameConstID: c.addStringConst(name),
})
if name == "main" {
c.mod.EntryFuncID = id
}
}

for i, fn := range funcs {
if err := c.compileFunc(i, fn); err != nil {
return nil, err
}
}
return c.mod, nil
}

func (c *compiler) addStringConst(s string) uint16 {
if id, ok := c.strConsts[s]; ok {
return id
}
id := uint16(len(c.mod.Consts))
c.mod.Consts = append(c.mod.Consts, ConstEntry{Tag: TagString, Payload: []byte(s)})
c.strConsts[s] = id
return id
}

func (c *compiler) addInt32Const(v int32) uint16 {
if id, ok := c.i32Consts[v]; ok {
return id
}
var buf [4]byte
binary.LittleEndian.PutUint32(buf[:], uint32(v))
id := uint16(len(c.mod.Consts))
c.mod.Consts = append(c.mod.Consts, ConstEntry{Tag: TagInt32, Payload: buf[:]})
c.i32Consts[v] = id
return id
}

func (c *compiler) addFloat32Const(v float32) uint16 {
bits := math.Float32bits(v)
if id, ok := c.f32Consts[bits]; ok {
return id
}
var buf [4]byte
binary.LittleEndian.PutUint32(buf[:], bits)
id := uint16(len(c.mod.Consts))
c.mod.Consts = append(c.mod.Consts, ConstEntry{Tag: TagFloat32, Payload: buf[:]})
c.f32Consts[bits] = id
return id
}

func isVoidType(t types.Type) bool {
if tup, ok := t.(*types.Tuple); ok && tup.Len() == 0 {
return true
}
return false
}

func isFloat32(t types.Type) bool {
b, ok := t.Underlying().(*types.Basic)
return ok && b.Kind() == types.Float32
}

func isBool(t types.Type) bool {
b, ok := t.Underlying().(*types.Basic)
return ok && b.Kind() == types.Bool
}

type patch struct {
pos    int
target *ssa.BasicBlock
}

func (c *compiler) compileFunc(funcIdx int, fn *ssa.Function) error {
c.mod.Funcs[funcIdx].CodeOffset = uint16(len(c.mod.Bytecode))

slots := make(map[ssa.Value]uint8)
nextSlot := uint8(0x10)
allocSlot := func() (uint8, error) {
if nextSlot >= 0xFC {
return 0, fmt.Errorf("func %s exceeds 60 Direct Page slots", fn.Name())
}
s := nextSlot
nextSlot += 4
return s, nil
}

for _, p := range fn.Params {
s, err := allocSlot()
if err != nil {
return err
}
slots[p] = s
}
for _, b := range fn.Blocks {
for _, instr := range b.Instrs {
if val, ok := instr.(ssa.Value); ok && !isVoidType(val.Type()) {
s, err := allocSlot()
if err != nil {
return err
}
slots[val] = s
}
}
}

emit := func(bs ...byte) { c.mod.Bytecode = append(c.mod.Bytecode, bs...) }
emitU16 := func(v uint16) {
c.mod.Bytecode = append(c.mod.Bytecode, byte(v), byte(v>>8))
}

emitConstInto := func(dst uint8, k *ssa.Const) error {
if k.Value == nil {
emit(OpLoadI16, dst, 0, 0)
return nil
}
switch {
case isFloat32(k.Type()):
f64, _ := constant.Float64Val(k.Value)
cid := c.addFloat32Const(float32(f64))
emit(OpLoadConst, dst)
emitU16(cid)
case isBool(k.Type()):
var v uint16
if constant.BoolVal(k.Value) {
v = 1
}
emit(OpLoadI16, dst)
emitU16(v)
default:
i64, ok := constant.Int64Val(k.Value)
if !ok {
return fmt.Errorf("unsupported constant %v", k)
}
if i64 >= -32768 && i64 <= 32767 {
emit(OpLoadI16, dst)
emitU16(uint16(int16(i64)))
} else {
cid := c.addInt32Const(int32(i64))
emit(OpLoadConst, dst)
emitU16(cid)
}
}
return nil
}

resolveVal := func(v ssa.Value) (uint8, error) {
if s, ok := slots[v]; ok {
return s, nil
}
if k, ok := v.(*ssa.Const); ok {
s, err := allocSlot()
if err != nil {
return 0, err
}
if err := emitConstInto(s, k); err != nil {
return 0, err
}
return s, nil
}
return 0, fmt.Errorf("unresolved SSA value %T (%s)", v, v.String())
}

// Parallel-copy-safe Phi elimination on edge from -> to
emitPhiMoves := func(from, to *ssa.BasicBlock) error {
predIdx := -1
for i, p := range to.Preds {
if p == from {
predIdx = i
break
}
}
if predIdx < 0 {
return nil
}
var phis []*ssa.Phi
for _, instr := range to.Instrs {
if phi, ok := instr.(*ssa.Phi); ok {
phis = append(phis, phi)
}
}
if len(phis) == 0 {
return nil
}
tmps := make([]uint8, len(phis))
for i, phi := range phis {
tmp, err := allocSlot()
if err != nil {
return err
}
tmps[i] = tmp
edge := phi.Edges[predIdx]
if k, ok := edge.(*ssa.Const); ok {
if err := emitConstInto(tmp, k); err != nil {
return err
}
} else {
src, err := resolveVal(edge)
if err != nil {
return err
}
emit(OpMov32, tmp, src)
}
}
for i, phi := range phis {
emit(OpMov32, slots[phi], tmps[i])
}
return nil
}

blockOffs := make(map[*ssa.BasicBlock]uint16)
var patches []patch

for _, b := range fn.Blocks {
blockOffs[b] = uint16(len(c.mod.Bytecode))
for _, instr := range b.Instrs {
switch ins := instr.(type) {
case *ssa.Phi:
// Handled at predecessor edges
case *ssa.BinOp:
dst := slots[ins]
x, err := resolveVal(ins.X)
if err != nil {
return err
}
y, err := resolveVal(ins.Y)
if err != nil {
return err
}
op, err := mapBinOp(ins.Op, isFloat32(ins.X.Type()))
if err != nil {
return err
}
emit(op, dst, x, y)

case *ssa.UnOp:
dst := slots[ins]
x, err := resolveVal(ins.X)
if err != nil {
return err
}
switch ins.Op {
case token.SUB:
if isFloat32(ins.Type()) {
emit(OpNegF32, dst, x)
} else {
emit(OpNegI32, dst, x)
}
default:
return fmt.Errorf("unsupported UnOp %v", ins.Op)
}

case *ssa.Convert:
dst := slots[ins]
x, err := resolveVal(ins.X)
if err != nil {
return err
}
switch {
case isFloat32(ins.Type()) && !isFloat32(ins.X.Type()):
emit(OpI32ToF32, dst, x)
case !isFloat32(ins.Type()) && isFloat32(ins.X.Type()):
emit(OpF32ToI32, dst, x)
default:
emit(OpMov32, dst, x)
}

case *ssa.Call:
if bi, ok := ins.Call.Value.(*ssa.Builtin); ok && bi.Name() == "println" {
for i, arg := range ins.Call.Args {
if i > 0 {
emit(OpPrintSpace)
}
s, err := resolveVal(arg)
if err != nil {
return err
}
switch {
case isFloat32(arg.Type()):
emit(OpPrintF32, s)
case isBool(arg.Type()):
emit(OpPrintBool, s)
default:
emit(OpPrintI32, s)
}
}
emit(OpPrintNL)
continue
}
callee, ok := ins.Call.Value.(*ssa.Function)
if !ok {
return fmt.Errorf("unsupported indirect call %s", ins.String())
}
fid, ok := c.funcIDs[callee]
if !ok {
return fmt.Errorf("unknown callee %s", callee.Name())
}
argSlots := make([]uint8, len(ins.Call.Args))
for i, arg := range ins.Call.Args {
s, err := resolveVal(arg)
if err != nil {
return err
}
argSlots[i] = s
}
dst := uint8(0)
if !isVoidType(ins.Type()) {
dst = slots[ins]
}
emit(OpCall, dst)
emitU16(fid)
emit(uint8(len(argSlots)))
emit(argSlots...)

case *ssa.Jump:
target := b.Succs[0]
if err := emitPhiMoves(b, target); err != nil {
return err
}
emit(OpJmp)
patches = append(patches, patch{pos: len(c.mod.Bytecode), target: target})
emitU16(0)

case *ssa.If:
cond, err := resolveVal(ins.Cond)
if err != nil {
return err
}
tBlk, fBlk := b.Succs[0], b.Succs[1]
// If false -> jump to false-edge trampoline; else fall through to true-edge
emit(OpJz, cond)
falsePatchPos := len(c.mod.Bytecode)
emitU16(0)

// True edge
if err := emitPhiMoves(b, tBlk); err != nil {
return err
}
emit(OpJmp)
patches = append(patches, patch{pos: len(c.mod.Bytecode), target: tBlk})
emitU16(0)

// False edge
falseOff := uint16(len(c.mod.Bytecode))
c.mod.Bytecode[falsePatchPos] = byte(falseOff)
c.mod.Bytecode[falsePatchPos+1] = byte(falseOff >> 8)
if err := emitPhiMoves(b, fBlk); err != nil {
return err
}
emit(OpJmp)
patches = append(patches, patch{pos: len(c.mod.Bytecode), target: fBlk})
emitU16(0)

case *ssa.Return:
if len(ins.Results) == 0 {
emit(OpRet, 0)
} else if len(ins.Results) == 1 {
r, err := resolveVal(ins.Results[0])
if err != nil {
return err
}
emit(OpRet, r)
} else {
return fmt.Errorf("multiple return values not yet enabled in Phase 1")
}

default:
return fmt.Errorf("unsupported SSA instruction %T: %s", instr, instr.String())
}
}
}

for _, p := range patches {
off := blockOffs[p.target]
c.mod.Bytecode[p.pos] = byte(off)
c.mod.Bytecode[p.pos+1] = byte(off >> 8)
}
c.mod.Funcs[funcIdx].FrameBytes = nextSlot - 0x10
return nil
}

func mapBinOp(op token.Token, isFloat bool) (uint8, error) {
if isFloat {
switch op {
case token.ADD:
return OpAddF32, nil
case token.SUB:
return OpSubF32, nil
case token.MUL:
return OpMulF32, nil
case token.QUO:
return OpDivF32, nil
case token.LSS:
return OpCmpLtF32, nil
case token.LEQ:
return OpCmpLeF32, nil
case token.EQL:
return OpCmpEqF32, nil
case token.NEQ:
return OpCmpNeF32, nil
case token.GTR:
return OpCmpGtF32, nil
case token.GEQ:
return OpCmpGeF32, nil
}
} else {
switch op {
case token.ADD:
return OpAddI32, nil
case token.SUB:
return OpSubI32, nil
case token.MUL:
return OpMulI32, nil
case token.QUO:
return OpDivI32, nil
case token.REM:
return OpModI32, nil
case token.LSS:
return OpCmpLtI32, nil
case token.LEQ:
return OpCmpLeI32, nil
case token.EQL:
return OpCmpEqI32, nil
case token.NEQ:
return OpCmpNeI32, nil
case token.GTR:
return OpCmpGtI32, nil
case token.GEQ:
return OpCmpGeI32, nil
}
}
return 0, fmt.Errorf("unsupported BinOp %v (float=%v)", op, isFloat)
}
""",
    "gozc/vm.go": r"""package main

import (
"encoding/binary"
"fmt"
"io"
"math"
)

type frame struct {
slots   [256]byte
retIP   uint16
dstSlot uint8
}

func RunRefVM(m *GozModule, out io.Writer) error {
stack := make([]frame, 1, 64)
sp := 0
ip := m.Funcs[m.EntryFuncID].CodeOffset
code := m.Bytecode

getU32 := func(f *frame, s uint8) uint32 {
return binary.LittleEndian.Uint32(f.slots[s : s+4])
}
setU32 := func(f *frame, s uint8, v uint32) {
binary.LittleEndian.PutUint32(f.slots[s:s+4], v)
}
getI32 := func(f *frame, s uint8) int32 { return int32(getU32(f, s)) }
setI32 := func(f *frame, s uint8, v int32) { setU32(f, s, uint32(v)) }
getF32 := func(f *frame, s uint8) float32 { return math.Float32frombits(getU32(f, s)) }
setF32 := func(f *frame, s uint8, v float32) { setU32(f, s, math.Float32bits(v)) }

boolToI32 := func(b bool) int32 {
if b {
return 1
}
return 0
}

for {
f := &stack[sp]
op := code[ip]
switch op {
case OpHalt:
return nil
case OpLoadI16:
v := int32(int16(binary.LittleEndian.Uint16(code[ip+2 : ip+4])))
setI32(f, code[ip+1], v)
ip += 4
case OpLoadConst:
cid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
c := m.Consts[cid]
copy(f.slots[code[ip+1]:code[ip+1]+4], c.Payload[:4])
ip += 4
case OpMov32:
setU32(f, code[ip+1], getU32(f, code[ip+2]))
ip += 3
case OpJmp:
ip = binary.LittleEndian.Uint16(code[ip+1 : ip+3])
case OpJz:
if getI32(f, code[ip+1]) == 0 {
ip = binary.LittleEndian.Uint16(code[ip+2 : ip+4])
} else {
ip += 4
}
case OpJnz:
if getI32(f, code[ip+1]) != 0 {
ip = binary.LittleEndian.Uint16(code[ip+2 : ip+4])
} else {
ip += 4
}
case OpAddI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])+getI32(f, code[ip+3]))
ip += 4
case OpSubI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])-getI32(f, code[ip+3]))
ip += 4
case OpMulI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])*getI32(f, code[ip+3]))
ip += 4
case OpDivI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])/getI32(f, code[ip+3]))
ip += 4
case OpModI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])%getI32(f, code[ip+3]))
ip += 4
case OpNegI32:
setI32(f, code[ip+1], -getI32(f, code[ip+2]))
ip += 3
case OpCmpLtI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) < getI32(f, code[ip+3])))
ip += 4
case OpCmpLeI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) <= getI32(f, code[ip+3])))
ip += 4
case OpCmpEqI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) == getI32(f, code[ip+3])))
ip += 4
case OpCmpNeI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) != getI32(f, code[ip+3])))
ip += 4
case OpCmpGtI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) > getI32(f, code[ip+3])))
ip += 4
case OpCmpGeI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) >= getI32(f, code[ip+3])))
ip += 4
case OpAddF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])+getF32(f, code[ip+3]))
ip += 4
case OpSubF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])-getF32(f, code[ip+3]))
ip += 4
case OpMulF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])*getF32(f, code[ip+3]))
ip += 4
case OpDivF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])/getF32(f, code[ip+3]))
ip += 4
case OpNegF32:
setF32(f, code[ip+1], -getF32(f, code[ip+2]))
ip += 3
case OpCmpLtF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) < getF32(f, code[ip+3])))
ip += 4
case OpCmpLeF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) <= getF32(f, code[ip+3])))
ip += 4
case OpCmpEqF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) == getF32(f, code[ip+3])))
ip += 4
case OpCmpNeF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) != getF32(f, code[ip+3])))
ip += 4
case OpCmpGtF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) > getF32(f, code[ip+3])))
ip += 4
case OpCmpGeF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) >= getF32(f, code[ip+3])))
ip += 4
case OpI32ToF32:
setF32(f, code[ip+1], float32(getI32(f, code[ip+2])))
ip += 3
case OpF32ToI32:
setI32(f, code[ip+1], int32(getF32(f, code[ip+2])))
ip += 3
case OpCall:
dst := code[ip+1]
fid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
argc := int(code[ip+4])
var nf frame
nf.retIP = ip + uint16(5+argc)
nf.dstSlot = dst
for i := 0; i < argc; i++ {
argSlot := code[ip+5+i]
setU32(&nf, uint8(0x10+i*4), getU32(f, argSlot))
}
stack = append(stack, nf)
sp++
ip = m.Funcs[fid].CodeOffset
case OpRet:
retSlot := code[ip+1]
if sp == 0 {
return nil
}
var retVal uint32
if retSlot != 0 {
retVal = getU32(f, retSlot)
}
retIP := f.retIP
dst := f.dstSlot
stack = stack[:sp]
sp--
if dst != 0 {
setU32(&stack[sp], dst, retVal)
}
ip = retIP
case OpPrintI32:
fmt.Fprintf(out, "%d", getI32(f, code[ip+1]))
ip += 2
case OpPrintF32:
fmt.Fprintf(out, "%g", getF32(f, code[ip+1]))
ip += 2
case OpPrintBool:
fmt.Fprintf(out, "%t", getI32(f, code[ip+1]) != 0)
ip += 2
case OpPrintSpace:
fmt.Fprint(out, " ")
ip++
case OpPrintNL:
fmt.Fprintln(out)
ip++
default:
return fmt.Errorf("unknown opcode 0x%02X at $%04X", op, ip)
}
}
}
""",
    "gozc/main.go": r"""package main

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
if strings.HasSuffix(inPath, ".goz") {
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
""",
    "tests/phase1/01_fib.go": r"""package main

func fib(n int) int {
a, b := 0, 1
for i := 0; i < n; i++ {
next := a + b
a = b
b = next
}
return a
}

func main() {
println(fib(30))
}
""",
    "tests/phase1/02_rec_fib.go": r"""package main

func rfib(n int) int {
if n <= 1 {
return n
}
return rfib(n-1) + rfib(n-2)
}

func main() {
println(rfib(15))
}
""",
    "tests/phase1/03_arith.go": r"""package main

func main() {
a := 100000
b := -37
println(a+b, a-b, a*b, a/b, a%b, -b)
}
""",
    "tests/phase1/04_float32.go": r"""package main

func main() {
var a float32 = 3.5
var b float32 = 2.0
c := (a + b) * (a - b) / b
println(int(c * 100.0))
println(a > b, a == b, -a < 0.0)
}
""",
    "tests/phase1/05_branch.go": r"""package main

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
""",
    "tests/phase1/06_gcd.go": r"""package main

func gcd(a, b int) int {
for b != 0 {
a, b = b, a%b
}
return a
}

func main() {
println(gcd(1071, 462), gcd(270, 192))
}
""",
    "tests/diff_test.py": r"""#!/usr/bin/env python3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOZC_DIR = ROOT / "gozc"
TEST_DIR = ROOT / "tests" / "phase1"
OUT_DIR = ROOT / "build" / "phase1"
OUT_DIR.mkdir(parents=True, exist_ok=True)

def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"cmd failed: {cmd}\nstdout:\n{p.stdout}\nstderr:\n{p.stderr}")
    return p.stdout + p.stderr

def main():
    gozc_bin = OUT_DIR / "gozc"
    run(["go", "build", "-o", str(gozc_bin), "."], cwd=GOZC_DIR)

    tests = sorted(TEST_DIR.glob("*.go"))
    passed = 0
    for t in tests:
        goz = OUT_DIR / (t.stem + ".goz")
        expected = run(["go", "run", str(t)])
        run([str(gozc_bin), "-o", str(goz), str(t)])
        actual = run([str(gozc_bin), "-run", str(goz)])
        if expected != actual:
            print(f"FAIL {t.name}:\n  expected: {expected!r}\n  actual:   {actual!r}")
            sys.exit(1)
        print(f"PASS {t.name} ({goz.stat().st_size} bytes) -> {actual.strip()}")
        passed += 1
    print(f"\nPhase 1 Gate: {passed}/{len(tests)} differential tests passed.")

if __name__ == "__main__":
    main()
""",
}

def main() -> None:
    for rel_path, content in FILES.items():
        path = ROOT / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print(f"wrote {path}")
    print("\nDone. Run Phase 1 verification:")
    print("  cd go_neo/gozc && go mod tidy && cd ../.. && python3 go_neo/tests/diff_test.py")

if __name__ == "__main__":
    main()
