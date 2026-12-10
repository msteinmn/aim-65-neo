package main

import (
"bytes"
	"encoding/binary"
"fmt"
"go/constant"
"go/token"
"go/types"
"math"
"os"
"sort"

"golang.org/x/tools/go/packages"
"golang.org/x/tools/go/ssa"
"golang.org/x/tools/go/ssa/ssautil"
)

type compiler struct {
	prog          *ssa.Program
	typeIDs       map[string]uint16
	mod           *GozModule
	funcIDs       map[*ssa.Function]uint16
	strConsts     map[string]uint16
	i32Consts     map[int32]uint16
	f32Consts     map[uint32]uint16
	deferCloseFID int32
}

func CompileFile(path string) (*GozModule, error) {
cfg := &packages.Config{
Mode: packages.NeedName | packages.NeedFiles | packages.NeedSyntax |
packages.NeedTypes | packages.NeedTypesInfo | packages.NeedImports | packages.NeedDeps,
}
pkgs, err := packages.Load(cfg, path)
if err != nil {
return nil, err
}
if packages.PrintErrors(pkgs) > 0 {
return nil, fmt.Errorf("type-check errors in %s", path)
}

prog, ssaPkgs := ssautil.AllPackages(pkgs, ssa.SanityCheckFunctions)
mainPkg := ssaPkgs[0]
mainPkg.Build()

c := &compiler{
		prog:      prog,
		typeIDs:   make(map[string]uint16),
mod:       &GozModule{},
funcIDs:   make(map[*ssa.Function]uint16),
strConsts: make(map[string]uint16),
i32Consts: make(map[int32]uint16),
f32Consts:     make(map[uint32]uint16),
	deferCloseFID: -1,
}

seen := make(map[*ssa.Function]bool)
	var funcs []*ssa.Function
	var addFunc func(fn *ssa.Function)
	addFunc = func(fn *ssa.Function) {
		if fn == nil || fn.Blocks == nil || seen[fn] || fn.Name() == "init" {
			return
		}
		seen[fn] = true
		funcs = append(funcs, fn)
		for _, anon := range fn.AnonFuncs {
			addFunc(anon)
		}
	}

	var memberNames []string
	for name := range mainPkg.Members {
		memberNames = append(memberNames, name)
	}
	sort.Strings(memberNames)

	for _, name := range memberNames {
		switch mem := mainPkg.Members[name].(type) {
		case *ssa.Function:
			addFunc(mem)
		case *ssa.Type:
			for _, t := range []types.Type{mem.Type(), types.NewPointer(mem.Type())} {
				mset := prog.MethodSets.MethodSet(t)
				for i := 0; i < mset.Len(); i++ {
					addFunc(prog.MethodValue(mset.At(i)))
				}
			}
		}
	}

	for _, fn := range funcs {
		id := uint16(len(c.mod.Funcs))
		c.funcIDs[fn] = id
		c.mod.Funcs = append(c.mod.Funcs, FuncEntry{
			ParamCount:  uint8(len(fn.FreeVars) + len(fn.Params)),
			NameConstID: c.addStringConst(fn.RelString(mainPkg.Pkg)),
		})
		if fn.Name() == "main" && fn.Signature.Recv() == nil && fn.Parent() == nil {
			c.mod.EntryFuncID = id
		}
	}

	for i, fn := range funcs {
if err := c.compileFunc(i, fn); err != nil {
return nil, err
}
}
if c.deferCloseFID >= 0 {
	c.mod.Funcs[c.deferCloseFID].CodeOffset = uint16(len(c.mod.Bytecode))
	c.mod.Funcs[c.deferCloseFID].FrameBytes = 4
	c.mod.Funcs[c.deferCloseFID].PtrMask = 0
	c.mod.Bytecode = append(c.mod.Bytecode, OpOsFileClose, 0, 0x10, 0, OpRet, 0)
}
c.mod.Bytecode = append(c.mod.Bytecode, OpUnwind, 0, 0)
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

func (c *compiler) addTypeDescriptor(t types.Type) uint16 {
	key := t.String()
	if id, ok := c.typeIDs[key]; ok {
		return id
	}
	mset := c.prog.MethodSets.MethodSet(t)
	type mentry struct{ nameID, fid uint16 }
	var entries []mentry
	for i := 0; i < mset.Len(); i++ {
		sel := mset.At(i)
		fn := c.prog.MethodValue(sel)
		if fid, ok := c.funcIDs[fn]; ok {
			entries = append(entries, mentry{c.addStringConst(sel.Obj().Name()), fid})
		}
	}
	var buf bytes.Buffer
	_ = binary.Write(&buf, binary.LittleEndian, uint16(len(entries)))
	for _, e := range entries {
		_ = binary.Write(&buf, binary.LittleEndian, e.nameID)
		_ = binary.Write(&buf, binary.LittleEndian, e.fid)
	}
	id := uint16(len(c.mod.Consts))
	c.mod.Consts = append(c.mod.Consts, ConstEntry{Tag: TagType, Payload: buf.Bytes()})
	c.typeIDs[key] = id
	return id
}

func isScalarValue(t types.Type) bool {
	switch u := t.Underlying().(type) {
	case *types.Basic:
		return u.Kind() != types.String
	case *types.Pointer, *types.Slice, *types.Map, *types.Chan, *types.Signature, *types.Interface:
		return true
	default:
		return false
	}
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

func isString(t types.Type) bool {
b, ok := t.Underlying().(*types.Basic)
return ok && b.Kind() == types.String
}

func isByteType(t types.Type) bool {
b, ok := t.Underlying().(*types.Basic)
return ok && (b.Kind() == types.Uint8 || b.Kind() == types.Int8 || b.Kind() == types.Bool)
}

func isByteSlice(t types.Type) bool {
sl, ok := t.Underlying().(*types.Slice)
return ok && isByteType(sl.Elem())
}

func isPointerLike(t types.Type) bool {
switch u := t.Underlying().(type) {
case *types.Pointer, *types.Slice, *types.Map, *types.Chan, *types.Signature, *types.Interface, *types.Struct, *types.Tuple:
return true
case *types.Basic:
return u.Kind() == types.String
default:
return false
}
}

func sizeOfType(t types.Type) int {
switch u := t.Underlying().(type) {
case *types.Basic:
if isByteType(u) {
return 1
}
return 4
case *types.Array:
return int(u.Len()) * sizeOfType(u.Elem())
case *types.Struct:
total := 0
for i := 0; i < u.NumFields(); i++ {
total += sizeOfType(u.Field(i).Type())
}
return total
default:
return 4
}
}

func fieldOffset(st *types.Struct, idx int) int {
off := 0
for i := 0; i < idx; i++ {
off += sizeOfType(st.Field(i).Type())
}
return off
}

type patch struct {
pos    int
target *ssa.BasicBlock
}

func (c *compiler) compileFunc(funcIdx int, fn *ssa.Function) error {
c.mod.Funcs[funcIdx].CodeOffset = uint16(len(c.mod.Bytecode))

slots := make(map[ssa.Value]uint8)
var ptrMask uint64
nextSlot := uint8(0x10)
allocSlot := func(isPtr bool) (uint8, error) {
if nextSlot >= 0xFC {
return 0, fmt.Errorf("func %s exceeds 60 Direct Page slots", fn.Name())
}
s := nextSlot
nextSlot += 4
idx := (s - 0x10) / 4
if isPtr && idx < 64 {
ptrMask |= (1 << idx)
}
return s, nil
}

for _, fv := range fn.FreeVars {
		s, err := allocSlot(isPointerLike(fv.Type()))
		if err != nil {
			return err
		}
		slots[fv] = s
	}
	for _, p := range fn.Params {
s, err := allocSlot(isPointerLike(p.Type()))
if err != nil {
return err
}
slots[p] = s
}
for _, b := range fn.Blocks {
for _, instr := range b.Instrs {
if val, ok := instr.(ssa.Value); ok && !isVoidType(val.Type()) {
s, err := allocSlot(isPointerLike(val.Type()))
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
case isString(k.Type()):
cid := c.addStringConst(constant.StringVal(k.Value))
emit(OpLoadStr, dst)
emitU16(cid)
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

// Rotating scratch pool (4 scalar + 2 pointer) so multi-const ops never collide
	var scalarPool [8]uint8
	var ptrPool [4]uint8
	scalarIdx, ptrIdx := 0, 0
	getConstScratch := func(isPtr bool) (uint8, error) {
		if isPtr {
			i := ptrIdx % len(ptrPool)
			ptrIdx++
			if ptrPool[i] == 0 {
				s, err := allocSlot(true)
				if err != nil {
					return 0, err
				}
				ptrPool[i] = s
			}
			return ptrPool[i], nil
		}
		i := scalarIdx % len(scalarPool)
		scalarIdx++
		if scalarPool[i] == 0 {
			s, err := allocSlot(false)
			if err != nil {
				return 0, err
			}
			scalarPool[i] = s
		}
		return scalarPool[i], nil
	}

resolveVal := func(v ssa.Value) (uint8, error) {
if s, ok := slots[v]; ok {
return s, nil
}
if k, ok := v.(*ssa.Const); ok {
s, err := getConstScratch(isPointerLike(k.Type()))
if err != nil {
return 0, err
}
if err := emitConstInto(s, k); err != nil {
return 0, err
}
return s, nil
}
if fnVal, ok := v.(*ssa.Function); ok {
			fid, exists := c.funcIDs[fnVal]
			if !exists {
				return 0, fmt.Errorf("unknown function value %s", fnVal.Name())
			}
			s, err := getConstScratch(true)
			if err != nil {
				return 0, err
			}
			emit(OpMakeClosure, s)
			emitU16(fid)
			emit(0)
			return s, nil
		}
		if g, ok := v.(*ssa.Global); ok {
			if g.Pkg != nil && g.Pkg.Pkg.Path() == "io" && g.Name() == "EOF" {
				s, err := getConstScratch(true)
				if err != nil {
					return 0, err
				}
				emit(OpLoadEOF, s)
				return s, nil
			}
		}
		return 0, fmt.Errorf("unresolved SSA value %T (%s)", v, v.String())
}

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
tmp, err := allocSlot(isPointerLike(phi.Type()))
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

case *ssa.Alloc:
dst := slots[ins]
ptrType := ins.Type().Underlying().(*types.Pointer)
sz := uint16(sizeOfType(ptrType.Elem()))
if sz == 0 {
sz = 4
}
emit(OpAlloc, dst)
emitU16(sz)

case *ssa.FieldAddr:
dst := slots[ins]
base, err := resolveVal(ins.X)
if err != nil {
return err
}
st := ins.X.Type().Underlying().(*types.Pointer).Elem().Underlying().(*types.Struct)
off := uint8(fieldOffset(st, ins.Field))
emit(OpFieldAddr, dst, base, off)

case *ssa.IndexAddr:
dst := slots[ins]
idxSlot, err := resolveVal(ins.Index)
if err != nil {
return err
}
baseSlot, err := resolveVal(ins.X)
if err != nil {
return err
}
var elemType types.Type
if sl, ok := ins.X.Type().Underlying().(*types.Slice); ok {
elemType = sl.Elem()
tmp, err := getConstScratch(true)
if err != nil {
return err
}
emit(OpLoad32, tmp, baseSlot)
baseSlot = tmp
} else {
arr := ins.X.Type().Underlying().(*types.Pointer).Elem().Underlying().(*types.Array)
elemType = arr.Elem()
}
if sizeOfType(elemType) == 1 {
emit(OpIndexAddr1, dst, baseSlot, idxSlot)
} else {
emit(OpIndexAddr4, dst, baseSlot, idxSlot)
}

case *ssa.MakeSlice:
dst := slots[ins]
lenSlot, err := resolveVal(ins.Len)
if err != nil {
return err
}
sl := ins.Type().Underlying().(*types.Slice)
elemSz := uint8(sizeOfType(sl.Elem()))
emit(OpMakeSlice, dst, lenSlot, elemSz)

case *ssa.Slice:
dst := slots[ins]
base, err := resolveVal(ins.X)
if err != nil {
return err
}
if ptr, ok := ins.X.Type().Underlying().(*types.Pointer); ok {
arr := ptr.Elem().Underlying().(*types.Array)
emit(OpSliceFromArr, dst, base, uint8(arr.Len()))
} else {
curSlot := base
if ins.Low != nil {
loSlot, err := resolveVal(ins.Low)
if err != nil {
return err
}
tmp, err := getConstScratch(true)
if err != nil {
return err
}
emit(OpSubSliceLo, tmp, curSlot, loSlot)
curSlot = tmp
}
if ins.High != nil {
hiSlot, err := resolveVal(ins.High)
if err != nil {
return err
}
if ins.Low != nil {
loSlot, err := resolveVal(ins.Low)
if err != nil {
return err
}
diffSlot, err := getConstScratch(false)
if err != nil {
return err
}
emit(OpSubI32, diffSlot, hiSlot, loSlot)
hiSlot = diffSlot
}
emit(OpSubSlice, dst, curSlot, hiSlot)
} else if curSlot != dst {
emit(OpMov32, dst, curSlot)
}
}

case *ssa.Store:
addr, err := resolveVal(ins.Addr)
if err != nil {
return err
}
val, err := resolveVal(ins.Val)
if err != nil {
return err
}
sz := sizeOfType(ins.Val.Type())
				if !isScalarValue(ins.Val.Type()) {
					tmpAddr, _ := getConstScratch(true)
					tmpSrc, _ := getConstScratch(true)
					tmpWord, _ := getConstScratch(false)
					for off := 0; off < sz; off += 4 {
						emit(OpFieldAddr, tmpSrc, val, uint8(off))
						emit(OpLoad32, tmpWord, tmpSrc)
						emit(OpFieldAddr, tmpAddr, addr, uint8(off))
						emit(OpStore32, tmpAddr, tmpWord)
					}
				} else if sz == 1 {
					emit(OpStore8, addr, val)
				} else {
					emit(OpStore32, addr, val)
				}

			case *ssa.Field:
				dst := slots[ins]
				base, err := resolveVal(ins.X)
				if err != nil {
					return err
				}
				st := ins.X.Type().Underlying().(*types.Struct)
				off := uint8(fieldOffset(st, ins.Field))
				tmp, err := getConstScratch(true)
				if err != nil {
					return err
				}
				emit(OpFieldAddr, tmp, base, off)
				if sizeOfType(ins.Type()) == 1 {
					emit(OpLoad8, dst, tmp)
				} else {
					emit(OpLoad32, dst, tmp)
				}

			case *ssa.MakeClosure:
				dst := slots[ins]
				fnVal := ins.Fn.(*ssa.Function)
				fid, ok := c.funcIDs[fnVal]
				if !ok {
					return fmt.Errorf("unknown closure func %s", fnVal.Name())
				}
				fvSlots := make([]uint8, len(ins.Bindings))
				for i, bnd := range ins.Bindings {
					s, err := resolveVal(bnd)
					if err != nil {
						return err
					}
					fvSlots[i] = s
				}
				emit(OpMakeClosure, dst)
				emitU16(fid)
				emit(uint8(len(fvSlots)))
				emit(fvSlots...)

			case *ssa.MakeInterface:
				dst := slots[ins]
				valSlot, err := resolveVal(ins.X)
				if err != nil {
					return err
				}
				tid := c.addTypeDescriptor(ins.X.Type())
				emit(OpMakeIface, dst, valSlot)
				emitU16(tid)

			case *ssa.TypeAssert:
				dst := slots[ins]
				ifSlot, err := resolveVal(ins.X)
				if err != nil {
					return err
				}
				tid := c.addTypeDescriptor(ins.AssertedType)
				if ins.CommaOk {
					emit(OpTypeAssertOk, dst, ifSlot)
				} else {
					emit(OpTypeAssert, dst, ifSlot)
				}
				emitU16(tid)

			case *ssa.MakeMap:
				dst := slots[ins]
				mt := ins.Type().Underlying().(*types.Map)
				keyKind := uint8(0)
				if isString(mt.Key()) {
					keyKind = 1
				}
				emit(OpMakeMap, dst, keyKind)

			case *ssa.MapUpdate:
				mSlot, err := resolveVal(ins.Map)
				if err != nil {
					return err
				}
				kSlot, err := resolveVal(ins.Key)
				if err != nil {
					return err
				}
				vSlot, err := resolveVal(ins.Value)
				if err != nil {
					return err
				}
				emit(OpMapSet, mSlot, kSlot, vSlot)

			case *ssa.Lookup:
				dst := slots[ins]
				mSlot, err := resolveVal(ins.X)
				if err != nil {
					return err
				}
				kSlot, err := resolveVal(ins.Index)
				if err != nil {
					return err
				}
				if ins.CommaOk {
					emit(OpMapGetOk, dst, mSlot, kSlot)
				} else {
					emit(OpMapGet, dst, mSlot, kSlot)
				}

			case *ssa.Extract:
				dst := slots[ins]
				tup, err := resolveVal(ins.Tuple)
				if err != nil {
					return err
				}
				tmp, err := getConstScratch(true)
				if err != nil {
					return err
				}
				emit(OpFieldAddr, tmp, tup, uint8(ins.Index*4))
				emit(OpLoad32, dst, tmp)

			case *ssa.MakeChan:
				dst := slots[ins]
				capSlot, err := resolveVal(ins.Size)
				if err != nil {
					return err
				}
				emit(OpMakeChan, dst, capSlot)

			case *ssa.Defer:
				argSlots := make([]uint8, len(ins.Call.Args))
				for i, arg := range ins.Call.Args {
					s, err := resolveVal(arg)
					if err != nil {
						return err
					}
					argSlots[i] = s
				}
				if callee, ok := ins.Call.Value.(*ssa.Function); ok && len(callee.FreeVars) == 0 {
					fid, exists := c.funcIDs[callee]
					if !exists && callee.Pkg != nil && callee.Pkg.Pkg.Path() == "os" && callee.Name() == "Close" {
						if c.deferCloseFID < 0 {
							c.deferCloseFID = int32(len(c.mod.Funcs))
							c.mod.Funcs = append(c.mod.Funcs, FuncEntry{
								ParamCount:  1,
								NameConstID: c.addStringConst("__os_file_close_defer"),
							})
						}
						fid = uint16(c.deferCloseFID)
						exists = true
					}
					if !exists {
						return fmt.Errorf("unknown defer callee %s", callee.Name())
					}
					emit(OpDefer, 0)
					emitU16(fid)
					emit(uint8(len(argSlots)))
					emit(argSlots...)
				} else {
					closSlot, err := resolveVal(ins.Call.Value)
					if err != nil {
						return err
					}
					emit(OpDefer, 1, closSlot, 0, uint8(len(argSlots)))
					emit(argSlots...)
				}

			case *ssa.RunDefers:
				emit(OpRunDefers, 0, 0)

			case *ssa.Panic:
				vSlot, err := resolveVal(ins.X)
				if err != nil {
					return err
				}
				emit(OpPanic, vSlot, 0)

			case *ssa.Go:
				callee, ok := ins.Call.Value.(*ssa.Function)
				if !ok {
					return fmt.Errorf("unsupported indirect go %s", ins.String())
				}
				fid, ok := c.funcIDs[callee]
				if !ok {
					return fmt.Errorf("unknown go callee %s", callee.Name())
				}
				argSlots := make([]uint8, len(ins.Call.Args))
				for i, arg := range ins.Call.Args {
					s, err := resolveVal(arg)
					if err != nil {
						return err
					}
					argSlots[i] = s
				}
				emit(OpGo, uint8(len(argSlots)))
				emitU16(fid)
				emit(argSlots...)

			case *ssa.Send:
				chSlot, err := resolveVal(ins.Chan)
				if err != nil {
					return err
				}
				valSlot, err := resolveVal(ins.X)
				if err != nil {
					return err
				}
				emit(OpChanSend, chSlot, valSlot)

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
case token.MUL:
					if g, ok := ins.X.(*ssa.Global); ok && g.Pkg != nil && g.Pkg.Pkg.Path() == "io" && g.Name() == "EOF" {
						emit(OpLoadEOF, dst)
						continue
					}
					if !isScalarValue(ins.Type()) {
						sz := sizeOfType(ins.Type())
						emit(OpAlloc, dst)
						emitU16(uint16(sz))
						tmpAddr, _ := getConstScratch(true)
						tmpSrc, _ := getConstScratch(true)
						tmpWord, _ := getConstScratch(false)
						for off := 0; off < sz; off += 4 {
							emit(OpFieldAddr, tmpSrc, x, uint8(off))
							emit(OpLoad32, tmpWord, tmpSrc)
							emit(OpFieldAddr, tmpAddr, dst, uint8(off))
							emit(OpStore32, tmpAddr, tmpWord)
						}
					} else if sizeOfType(ins.Type()) == 1 {
						emit(OpLoad8, dst, x)
					} else {
						emit(OpLoad32, dst, x)
					}
				case token.ARROW:
					emit(OpChanRecv, dst, x)
default:
return fmt.Errorf("unsupported UnOp %v", ins.Op)
}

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

case *ssa.Convert:
dst := slots[ins]
x, err := resolveVal(ins.X)
if err != nil {
return err
}
switch {
case isByteSlice(ins.Type()) && isString(ins.X.Type()):
emit(OpStrToBytes, dst, x)
case isString(ins.Type()) && isByteSlice(ins.X.Type()):
emit(OpBytesToStr, dst, x)
case isFloat32(ins.Type()) && !isFloat32(ins.X.Type()):
emit(OpI32ToF32, dst, x)
case !isFloat32(ins.Type()) && isFloat32(ins.X.Type()):
emit(OpF32ToI32, dst, x)
default:
emit(OpMov32, dst, x)
}

case *ssa.Call:
				if ins.Call.IsInvoke() {
					recvSlot, err := resolveVal(ins.Call.Value)
					if err != nil {
						return err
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
					mnameID := c.addStringConst(ins.Call.Method.Name())
					emit(OpCallIface, dst, recvSlot)
					emitU16(mnameID)
					emit(uint8(len(argSlots)))
					emit(argSlots...)
					continue
				}
if bi, ok := ins.Call.Value.(*ssa.Builtin); ok {
switch bi.Name() {
case "delete":
						mSlot, err := resolveVal(ins.Call.Args[0])
						if err != nil {
							return err
						}
						kSlot, err := resolveVal(ins.Call.Args[1])
						if err != nil {
							return err
						}
						emit(OpMapDelete, mSlot, kSlot)
						continue
					case "ssa:wrapnilchk":
						dst := slots[ins]
						s, err := resolveVal(ins.Call.Args[0])
						if err != nil {
							return err
						}
						emit(OpMov32, dst, s)
						continue
					case "recover":
						dst := uint8(0)
						if !isVoidType(ins.Type()) {
							dst = slots[ins]
						}
						emit(OpRecover, dst, 0)
						continue
					case "len":
dst := slots[ins]
s, err := resolveVal(ins.Call.Args[0])
if err != nil {
return err
}
emit(OpLen, dst, s)
continue
case "println":
for i, arg := range ins.Call.Args {
if i > 0 {
emit(OpPrintSpace)
}
s, err := resolveVal(arg)
if err != nil {
return err
}
switch {
case isString(arg.Type()):
emit(OpPrintStr, s)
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
				if callee, ok := ins.Call.Value.(*ssa.Function); ok && len(callee.FreeVars) == 0 {
					if callee.Pkg != nil && callee.Pkg.Pkg.Path() == "os" {
						switch callee.Name() {
						case "ReadFile":
							emit(OpOsReadFile, dst, argSlots[0], 0)
							continue
						case "WriteFile":
							emit(OpOsWriteFile, dst, argSlots[0], argSlots[1])
							continue
						case "Open":
							flagSlot, err := getConstScratch(false)
							if err != nil { return err }
							emit(OpLoadI16, flagSlot, 0, 0)
							emit(OpOsOpenFile, dst, argSlots[0], flagSlot)
							continue
						case "Create":
							flagSlot, err := getConstScratch(false)
							if err != nil { return err }
							fl := uint16(NeoFlagWronly | NeoFlagCreate | NeoFlagTrunc)
							emit(OpLoadI16, flagSlot, byte(fl), byte(fl>>8))
							emit(OpOsOpenFile, dst, argSlots[0], flagSlot)
							continue
						case "OpenFile":
							flagArg := ins.Call.Args[1]
							k, isConst := flagArg.(*ssa.Const)
							if !isConst {
								return fmt.Errorf("os.OpenFile flag must be a compile-time constant expression")
							}
							hostFlags, _ := constant.Int64Val(k.Value)
							var neoFlags uint32
							if (int(hostFlags) & os.O_RDWR) == os.O_RDWR && os.O_RDWR != 0 {
								return fmt.Errorf("os.OpenFile: os.O_RDWR is not supported on SD-DOS; use O_RDONLY or O_WRONLY")
							}
							if (int(hostFlags) & os.O_WRONLY) != 0 { neoFlags |= NeoFlagWronly }
							if (int(hostFlags) & os.O_CREATE) != 0 { neoFlags |= NeoFlagCreate }
							if (int(hostFlags) & os.O_TRUNC)  != 0 { neoFlags |= NeoFlagTrunc }
							if (int(hostFlags) & os.O_APPEND) != 0 { neoFlags |= NeoFlagAppend }
							flagSlot, err := getConstScratch(false)
							if err != nil { return err }
							emit(OpLoadI16, flagSlot, byte(neoFlags), byte(neoFlags>>8))
							emit(OpOsOpenFile, dst, argSlots[0], flagSlot)
							continue
						case "Read":
							emit(OpOsFileRead, dst, argSlots[0], argSlots[1])
							continue
						case "Write", "WriteString":
							emit(OpOsFileWrite, dst, argSlots[0], argSlots[1])
							continue
						case "Close":
							emit(OpOsFileClose, dst, argSlots[0], 0)
							continue
						case "Remove":
							emit(OpOsRemove, dst, argSlots[0], 0)
							continue
						case "Rename":
							emit(OpOsRename, dst, argSlots[0], argSlots[1])
							continue
						case "Mkdir":
							emit(OpOsMkdir, dst, argSlots[0], 0)
							continue
						case "Chdir":
							emit(OpOsChdir, dst, argSlots[0], 0)
							continue
						case "Getwd":
							emit(OpOsGetwd, dst)
							continue
						default:
							return fmt.Errorf("unsupported os.%s on AIM-65 NEO SD-DOS", callee.Name())
						}
					}
					fid, exists := c.funcIDs[callee]
					if !exists {
						return fmt.Errorf("unknown callee %s", callee.Name())
					}
					emit(OpCall, dst)
					emitU16(fid)
					emit(uint8(len(argSlots)))
					emit(argSlots...)
				} else {
					closSlot, err := resolveVal(ins.Call.Value)
					if err != nil {
						return err
					}
					emit(OpCallClosure, dst, closSlot, uint8(len(argSlots)))
					emit(argSlots...)
				}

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
emit(OpJz, cond)
falsePatchPos := len(c.mod.Bytecode)
emitU16(0)

if err := emitPhiMoves(b, tBlk); err != nil {
return err
}
emit(OpJmp)
patches = append(patches, patch{pos: len(c.mod.Bytecode), target: tBlk})
emitU16(0)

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
return fmt.Errorf("multiple return values not yet enabled")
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
c.mod.Funcs[funcIdx].PtrMask = ptrMask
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
