package main

import (
"encoding/binary"
"fmt"
"io"
"math"
"os"
)

type deferRec struct {
	kind   uint8
	target uint32
	args   []uint32
}

type frame struct {
	slots   [256]byte
	retIP   uint16
	dstSlot uint8
	defers  []deferRec
}

type gState int

const (
gDead gState = iota
gRunnable
gBlocked
)

type goroutine struct {
	state     gState
	stack     []frame
	ip        uint16
	panicking bool
	panicVal  uint32
}

type sendWaiter struct {
gid int
val uint32
}

type recvWaiter struct {
gid     int
dstSlot uint8
}

type vmChan struct {
cap    int
buf    []uint32
sendQ  []sendWaiter
recvQ  []recvWaiter
}

type vmMap struct {
keyKind uint8
intData map[uint32]uint32
strData map[string]uint32
}

func RunRefVM(m *GozModule, out io.Writer) error {
gs := []*goroutine{
{
state: gRunnable,
stack: make([]frame, 1, 16),
ip:    m.Funcs[m.EntryFuncID].CodeOffset,
},
}
cur := 0
code := m.Bytecode
var chans []*vmChan
	var maps []*vmMap

heap := make([]byte, 0, 65536)
const heapBase = uint32(0x1000)
heapAlloc := func(sz int) uint32 {
if sz < 4 {
sz = 4
}
sz = (sz + 3) &^ 3
ptr := heapBase + uint32(len(heap))
heap = append(heap, make([]byte, sz)...)
return ptr
}

var osFiles [4]*os.File
defer func() {
	for i := range osFiles {
		if osFiles[i] != nil {
			_ = osFiles[i].Close()
			osFiles[i] = nil
		}
	}
}()
var eofErrHandle uint32

makeStrObj := func(s string) uint32 {
	dp := heapAlloc(len(s))
	copy(heap[dp-heapBase:], s)
	hdr := heapAlloc(12)
	off := hdr - heapBase
	binary.LittleEndian.PutUint32(heap[off:off+4], dp)
	binary.LittleEndian.PutUint32(heap[off+4:off+8], uint32(len(s)))
	binary.LittleEndian.PutUint32(heap[off+8:off+12], uint32(len(s)))
	return hdr
}
makeErrObj := func(msg string) uint32 {
	sh := makeStrObj(msg)
	ih := heapAlloc(8)
	off := ih - heapBase
	binary.LittleEndian.PutUint32(heap[off:off+4], 0xFFFE)
	binary.LittleEndian.PutUint32(heap[off+4:off+8], sh)
	return ih
}
getEOF := func() uint32 {
	if eofErrHandle == 0 {
		eofErrHandle = makeErrObj("EOF")
	}
	return eofErrHandle
}
readStrObj := func(h uint32) string {
	hdr := h - heapBase
	dp := binary.LittleEndian.Uint32(heap[hdr:hdr+4]) - heapBase
	ln := binary.LittleEndian.Uint32(heap[hdr+4 : hdr+8])
	return string(heap[dp : dp+ln])
}
makeTuple := func(a, b uint32) uint32 {
	tup := heapAlloc(8)
	off := tup - heapBase
	binary.LittleEndian.PutUint32(heap[off:off+4], a)
	binary.LittleEndian.PutUint32(heap[off+4:off+8], b)
	return tup
}

getU32 := func(f *frame, s uint8) uint32 { return binary.LittleEndian.Uint32(f.slots[s : s+4]) }
setU32 := func(f *frame, s uint8, v uint32) { binary.LittleEndian.PutUint32(f.slots[s:s+4], v) }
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

scheduleNext := func() error {
n := len(gs)
for i := 1; i <= n; i++ {
cand := (cur + i) % n
if gs[cand].state == gRunnable {
cur = cand
return nil
}
}
return fmt.Errorf("all goroutines are asleep - deadlock")
}

for {
g := gs[cur]
f := &g.stack[len(g.stack)-1]
ip := g.ip
op := code[ip]
switch op {
case OpHalt:
return nil
case OpLoadI16:
v := int32(int16(binary.LittleEndian.Uint16(code[ip+2 : ip+4])))
setI32(f, code[ip+1], v)
g.ip = ip + 4
case OpLoadConst:
cid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
copy(f.slots[code[ip+1]:code[ip+1]+4], m.Consts[cid].Payload[:4])
g.ip = ip + 4
case OpMov32:
setU32(f, code[ip+1], getU32(f, code[ip+2]))
g.ip = ip + 3
case OpJmp:
g.ip = binary.LittleEndian.Uint16(code[ip+1 : ip+3])
case OpJz:
if getI32(f, code[ip+1]) == 0 {
g.ip = binary.LittleEndian.Uint16(code[ip+2 : ip+4])
} else {
g.ip = ip + 4
}
case OpJnz:
if getI32(f, code[ip+1]) != 0 {
g.ip = binary.LittleEndian.Uint16(code[ip+2 : ip+4])
} else {
g.ip = ip + 4
}
case OpAddI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])+getI32(f, code[ip+3]))
g.ip = ip + 4
case OpSubI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])-getI32(f, code[ip+3]))
g.ip = ip + 4
case OpMulI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])*getI32(f, code[ip+3]))
g.ip = ip + 4
case OpDivI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])/getI32(f, code[ip+3]))
g.ip = ip + 4
case OpModI32:
setI32(f, code[ip+1], getI32(f, code[ip+2])%getI32(f, code[ip+3]))
g.ip = ip + 4
case OpNegI32:
setI32(f, code[ip+1], -getI32(f, code[ip+2]))
g.ip = ip + 3
case OpCmpLtI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) < getI32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpLeI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) <= getI32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpEqI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) == getI32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpNeI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) != getI32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpGtI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) > getI32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpGeI32:
setI32(f, code[ip+1], boolToI32(getI32(f, code[ip+2]) >= getI32(f, code[ip+3])))
g.ip = ip + 4
case OpAddF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])+getF32(f, code[ip+3]))
g.ip = ip + 4
case OpSubF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])-getF32(f, code[ip+3]))
g.ip = ip + 4
case OpMulF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])*getF32(f, code[ip+3]))
g.ip = ip + 4
case OpDivF32:
setF32(f, code[ip+1], getF32(f, code[ip+2])/getF32(f, code[ip+3]))
g.ip = ip + 4
case OpNegF32:
setF32(f, code[ip+1], -getF32(f, code[ip+2]))
g.ip = ip + 3
case OpCmpLtF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) < getF32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpLeF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) <= getF32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpEqF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) == getF32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpNeF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) != getF32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpGtF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) > getF32(f, code[ip+3])))
g.ip = ip + 4
case OpCmpGeF32:
setI32(f, code[ip+1], boolToI32(getF32(f, code[ip+2]) >= getF32(f, code[ip+3])))
g.ip = ip + 4
case OpI32ToF32:
setF32(f, code[ip+1], float32(getI32(f, code[ip+2])))
g.ip = ip + 3
case OpF32ToI32:
setI32(f, code[ip+1], int32(getF32(f, code[ip+2])))
g.ip = ip + 3
case OpCall:
dst := code[ip+1]
fid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
argc := int(code[ip+4])
var nf frame
nf.retIP = ip + uint16(5+argc)
nf.dstSlot = dst
for i := 0; i < argc; i++ {
argSlot := code[int(ip)+5+i]
setU32(&nf, uint8(0x10+i*4), getU32(f, argSlot))
}
g.stack = append(g.stack, nf)
g.ip = m.Funcs[fid].CodeOffset
case OpRet:
retSlot := code[ip+1]
if len(g.stack) == 1 {
if cur == 0 {
return nil
}
g.state = gDead
if err := scheduleNext(); err != nil {
return err
}
continue
}
var retVal uint32
if retSlot != 0 {
retVal = getU32(f, retSlot)
}
retIP := f.retIP
dst := f.dstSlot
g.stack = g.stack[:len(g.stack)-1]
if dst != 0 {
setU32(&g.stack[len(g.stack)-1], dst, retVal)
}
g.ip = retIP
case OpPrintI32:
fmt.Fprintf(out, "%d", getI32(f, code[ip+1]))
g.ip = ip + 2
case OpPrintF32:
fmt.Fprintf(out, "%g", getF32(f, code[ip+1]))
g.ip = ip + 2
case OpPrintBool:
fmt.Fprintf(out, "%t", getI32(f, code[ip+1]) != 0)
g.ip = ip + 2
case OpPrintSpace:
fmt.Fprint(out, " ")
g.ip = ip + 1
case OpPrintNL:
fmt.Fprintln(out)
g.ip = ip + 1
case OpAlloc:
sz := int(binary.LittleEndian.Uint16(code[ip+2 : ip+4]))
setU32(f, code[ip+1], heapAlloc(sz))
g.ip = ip + 4
case OpLoad32:
ptr := getU32(f, code[ip+2]) - heapBase
setU32(f, code[ip+1], binary.LittleEndian.Uint32(heap[ptr:ptr+4]))
g.ip = ip + 3
case OpStore32:
ptr := getU32(f, code[ip+1]) - heapBase
binary.LittleEndian.PutUint32(heap[ptr:ptr+4], getU32(f, code[ip+2]))
g.ip = ip + 3
case OpLoad8:
ptr := getU32(f, code[ip+2]) - heapBase
setU32(f, code[ip+1], uint32(heap[ptr]))
g.ip = ip + 3
case OpStore8:
ptr := getU32(f, code[ip+1]) - heapBase
heap[ptr] = byte(getU32(f, code[ip+2]))
g.ip = ip + 3
case OpFieldAddr:
setU32(f, code[ip+1], getU32(f, code[ip+2])+uint32(code[ip+3]))
g.ip = ip + 4
case OpIndexAddr1:
setU32(f, code[ip+1], getU32(f, code[ip+2])+uint32(getI32(f, code[ip+3])))
g.ip = ip + 4
case OpIndexAddr4:
setU32(f, code[ip+1], getU32(f, code[ip+2])+uint32(getI32(f, code[ip+3])*4))
g.ip = ip + 4
case OpSliceFromArr:
hdr := heapAlloc(12)
dataPtr := getU32(f, code[ip+2])
ln := uint32(code[ip+3])
off := hdr - heapBase
binary.LittleEndian.PutUint32(heap[off:off+4], dataPtr)
binary.LittleEndian.PutUint32(heap[off+4:off+8], ln)
binary.LittleEndian.PutUint32(heap[off+8:off+12], ln)
setU32(f, code[ip+1], hdr)
g.ip = ip + 4
case OpLen:
h := getU32(f, code[ip+2])
if h&0x40000000 != 0 {
mm := maps[h&0xFF]
if mm.keyKind == 1 {
setU32(f, code[ip+1], uint32(len(mm.strData)))
} else {
setU32(f, code[ip+1], uint32(len(mm.intData)))
}
} else {
hdr := h - heapBase
setU32(f, code[ip+1], binary.LittleEndian.Uint32(heap[hdr+4:hdr+8]))
}
g.ip = ip + 3
case OpLoadStr:
cid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
raw := m.Consts[cid].Payload
dataPtr := heapAlloc(len(raw))
copy(heap[dataPtr-heapBase:], raw)
hdr := heapAlloc(12)
off := hdr - heapBase
binary.LittleEndian.PutUint32(heap[off:off+4], dataPtr)
binary.LittleEndian.PutUint32(heap[off+4:off+8], uint32(len(raw)))
setU32(f, code[ip+1], hdr)
g.ip = ip + 4
case OpStrToBytes, OpBytesToStr:
srcHdr := getU32(f, code[ip+2]) - heapBase
srcData := binary.LittleEndian.Uint32(heap[srcHdr:srcHdr+4]) - heapBase
ln := int(binary.LittleEndian.Uint32(heap[srcHdr+4 : srcHdr+8]))
dstData := heapAlloc(ln)
copy(heap[dstData-heapBase:dstData-heapBase+uint32(ln)], heap[srcData:srcData+uint32(ln)])
dstHdr := heapAlloc(12)
off := dstHdr - heapBase
binary.LittleEndian.PutUint32(heap[off:off+4], dstData)
binary.LittleEndian.PutUint32(heap[off+4:off+8], uint32(ln))
binary.LittleEndian.PutUint32(heap[off+8:off+12], uint32(ln))
setU32(f, code[ip+1], dstHdr)
g.ip = ip + 3
case OpPrintStr:
hdr := getU32(f, code[ip+1]) - heapBase
dataPtr := binary.LittleEndian.Uint32(heap[hdr:hdr+4]) - heapBase
ln := binary.LittleEndian.Uint32(heap[hdr+4 : hdr+8])
_, _ = out.Write(heap[dataPtr : dataPtr+ln])
g.ip = ip + 2

// Phase 5: Goroutines & Channels
case OpMakeChan:
capVal := int(getI32(f, code[ip+2]))
ch := &vmChan{cap: capVal}
idx := uint32(len(chans))
chans = append(chans, ch)
setU32(f, code[ip+1], 0x80000000|idx)
g.ip = ip + 3
case OpGo:
argc := int(code[ip+1])
fid := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
ng := &goroutine{
state: gRunnable,
stack: make([]frame, 1, 16),
ip:    m.Funcs[fid].CodeOffset,
}
for i := 0; i < argc; i++ {
argSlot := code[int(ip)+4+i]
setU32(&ng.stack[0], uint8(0x10+i*4), getU32(f, argSlot))
}
gs = append(gs, ng)
g.ip = ip + uint16(4+argc)
case OpChanSend:
chIdx := getU32(f, code[ip+1]) & 0x7FFFFFFF
val := getU32(f, code[ip+2])
ch := chans[chIdx]
g.ip = ip + 3
if len(ch.recvQ) > 0 {
rw := ch.recvQ[0]
ch.recvQ = ch.recvQ[1:]
rg := gs[rw.gid]
setU32(&rg.stack[len(rg.stack)-1], rw.dstSlot, val)
rg.state = gRunnable
} else if len(ch.buf) < ch.cap {
ch.buf = append(ch.buf, val)
} else {
ch.sendQ = append(ch.sendQ, sendWaiter{gid: cur, val: val})
g.state = gBlocked
if err := scheduleNext(); err != nil {
return err
}
}
case OpChanRecv:
dst := code[ip+1]
chIdx := getU32(f, code[ip+2]) & 0x7FFFFFFF
ch := chans[chIdx]
g.ip = ip + 3
if len(ch.buf) > 0 {
val := ch.buf[0]
ch.buf = ch.buf[1:]
setU32(f, dst, val)
if len(ch.sendQ) > 0 {
sw := ch.sendQ[0]
ch.sendQ = ch.sendQ[1:]
ch.buf = append(ch.buf, sw.val)
gs[sw.gid].state = gRunnable
}
} else if len(ch.sendQ) > 0 {
sw := ch.sendQ[0]
ch.sendQ = ch.sendQ[1:]
setU32(f, dst, sw.val)
gs[sw.gid].state = gRunnable
} else {
ch.recvQ = append(ch.recvQ, recvWaiter{gid: cur, dstSlot: dst})
g.state = gBlocked
if err := scheduleNext(); err != nil {
return err
}
}

// Phase 7A: Hash Maps
case OpMakeMap:
kk := code[ip+2]
mm := &vmMap{keyKind: kk, intData: make(map[uint32]uint32), strData: make(map[string]uint32)}
idx := uint32(len(maps))
maps = append(maps, mm)
setU32(f, code[ip+1], 0x40000000|idx)
g.ip = ip + 3
case OpMapSet:
mm := maps[getU32(f, code[ip+1])&0xFF]
k := getU32(f, code[ip+2])
v := getU32(f, code[ip+3])
if mm.keyKind == 1 {
hdr := k - heapBase
dp := binary.LittleEndian.Uint32(heap[hdr:hdr+4]) - heapBase
ln := binary.LittleEndian.Uint32(heap[hdr+4 : hdr+8])
mm.strData[string(heap[dp:dp+ln])] = v
} else {
mm.intData[k] = v
}
g.ip = ip + 4
case OpMapGet, OpMapGetOk:
mm := maps[getU32(f, code[ip+2])&0xFF]
k := getU32(f, code[ip+3])
var v uint32
var ok bool
if mm.keyKind == 1 {
hdr := k - heapBase
dp := binary.LittleEndian.Uint32(heap[hdr:hdr+4]) - heapBase
ln := binary.LittleEndian.Uint32(heap[hdr+4 : hdr+8])
v, ok = mm.strData[string(heap[dp:dp+ln])]
} else {
v, ok = mm.intData[k]
}
if op == OpMapGet {
setU32(f, code[ip+1], v)
} else {
tup := heapAlloc(8)
off := tup - heapBase
binary.LittleEndian.PutUint32(heap[off:off+4], v)
if ok {
binary.LittleEndian.PutUint32(heap[off+4:off+8], 1)
}
setU32(f, code[ip+1], tup)
}
g.ip = ip + 4
case OpMapDelete:
mm := maps[getU32(f, code[ip+1])&0xFF]
k := getU32(f, code[ip+2])
if mm.keyKind == 1 {
hdr := k - heapBase
dp := binary.LittleEndian.Uint32(heap[hdr:hdr+4]) - heapBase
ln := binary.LittleEndian.Uint32(heap[hdr+4 : hdr+8])
delete(mm.strData, string(heap[dp:dp+ln]))
} else {
delete(mm.intData, k)
}
g.ip = ip + 3

// Phase 7B: Closures & Interfaces
case OpMakeClosure:
dst := code[ip+1]
fid := uint32(binary.LittleEndian.Uint16(code[ip+2 : ip+4]))
nfree := int(code[ip+4])
ptr := heapAlloc(8 + nfree*4)
off := ptr - heapBase
binary.LittleEndian.PutUint32(heap[off:off+4], fid)
binary.LittleEndian.PutUint32(heap[off+4:off+8], uint32(nfree))
for i := 0; i < nfree; i++ {
fvVal := getU32(f, code[int(ip)+5+i])
binary.LittleEndian.PutUint32(heap[off+uint32(8+i*4):off+uint32(12+i*4)], fvVal)
}
setU32(f, dst, ptr)
g.ip = ip + uint16(5+nfree)

case OpCallClosure:
dst := code[ip+1]
closPtr := getU32(f, code[ip+2]) - heapBase
argc := int(code[ip+3])
fid := uint16(binary.LittleEndian.Uint32(heap[closPtr : closPtr+4]))
nfree := int(binary.LittleEndian.Uint32(heap[closPtr+4 : closPtr+8]))
var nf frame
nf.retIP = ip + uint16(4+argc)
nf.dstSlot = dst
for i := 0; i < nfree; i++ {
fv := binary.LittleEndian.Uint32(heap[closPtr+uint32(8+i*4) : closPtr+uint32(12+i*4)])
setU32(&nf, uint8(0x10+i*4), fv)
}
for i := 0; i < argc; i++ {
argSlot := code[int(ip)+4+i]
setU32(&nf, uint8(0x10+(nfree+i)*4), getU32(f, argSlot))
}
g.stack = append(g.stack, nf)
g.ip = m.Funcs[fid].CodeOffset

case OpMakeIface:
dst := code[ip+1]
val := getU32(f, code[ip+2])
tid := uint32(binary.LittleEndian.Uint16(code[ip+3 : ip+5]))
ptr := heapAlloc(8)
off := ptr - heapBase
binary.LittleEndian.PutUint32(heap[off:off+4], tid)
binary.LittleEndian.PutUint32(heap[off+4:off+8], val)
setU32(f, dst, ptr)
g.ip = ip + 5

case OpCallIface:
dst := code[ip+1]
ifPtr := getU32(f, code[ip+2]) - heapBase
mnameID := binary.LittleEndian.Uint16(code[ip+3 : ip+5])
argc := int(code[ip+5])
tid := binary.LittleEndian.Uint32(heap[ifPtr : ifPtr+4])
recvVal := binary.LittleEndian.Uint32(heap[ifPtr+4 : ifPtr+8])
if tid == 0xFFFE && m.ConstString(mnameID) == "Error" {
	if dst != 0 {
		setU32(f, dst, recvVal)
	}
	g.ip = ip + uint16(6+argc)
	continue
}
td := m.Consts[tid].Payload
mcnt := int(binary.LittleEndian.Uint16(td[0:2]))
fid := uint16(0xFFFF)
for i := 0; i < mcnt; i++ {
nm := binary.LittleEndian.Uint16(td[2+i*4 : 4+i*4])
if nm == mnameID {
fid = binary.LittleEndian.Uint16(td[4+i*4 : 6+i*4])
break
}
}
if fid == 0xFFFF {
return fmt.Errorf("interface method not found")
}
var nf frame
nf.retIP = ip + uint16(6+argc)
nf.dstSlot = dst
setU32(&nf, 0x10, recvVal)
for i := 0; i < argc; i++ {
argSlot := code[int(ip)+6+i]
setU32(&nf, uint8(0x14+i*4), getU32(f, argSlot))
}
g.stack = append(g.stack, nf)
g.ip = m.Funcs[fid].CodeOffset

case OpTypeAssert, OpTypeAssertOk:
dst := code[ip+1]
rawIf := getU32(f, code[ip+2])
wantTid := uint32(binary.LittleEndian.Uint16(code[ip+3 : ip+5]))
var gotTid, val uint32
if rawIf != 0 {
ifPtr := rawIf - heapBase
gotTid = binary.LittleEndian.Uint32(heap[ifPtr : ifPtr+4])
val = binary.LittleEndian.Uint32(heap[ifPtr+4 : ifPtr+8])
}
matched := rawIf != 0 && gotTid == wantTid
if op == OpTypeAssert {
if !matched {
return fmt.Errorf("interface conversion panic")
}
setU32(f, dst, val)
} else {
tup := heapAlloc(8)
off := tup - heapBase
if matched {
binary.LittleEndian.PutUint32(heap[off:off+4], val)
binary.LittleEndian.PutUint32(heap[off+4:off+8], 1)
}
setU32(f, dst, tup)
}
g.ip = ip + 5

// Phase 7C: Defer, Panic, Recover
case OpDefer:
kind := code[ip+1]
tgt := binary.LittleEndian.Uint16(code[ip+2 : ip+4])
argc := int(code[ip+4])
rec := deferRec{kind: kind, args: make([]uint32, argc)}
if kind == 0 {
rec.target = uint32(tgt)
} else {
rec.target = getU32(f, uint8(tgt&0xFF))
}
for i := 0; i < argc; i++ {
rec.args[i] = getU32(f, code[int(ip)+5+i])
}
f.defers = append(f.defers, rec)
g.ip = ip + uint16(5+argc)

case OpRunDefers:
if len(f.defers) > 0 {
rec := f.defers[len(f.defers)-1]
f.defers = f.defers[:len(f.defers)-1]
var nf frame
nf.retIP = ip // re-enter OpRunDefers until empty
nf.dstSlot = 0
var fid uint16
argOff := 0
if rec.kind == 0 {
fid = uint16(rec.target)
} else {
cp := rec.target - heapBase
fid = uint16(binary.LittleEndian.Uint32(heap[cp : cp+4]))
nfree := int(binary.LittleEndian.Uint32(heap[cp+4 : cp+8]))
for i := 0; i < nfree; i++ {
setU32(&nf, uint8(0x10+i*4), binary.LittleEndian.Uint32(heap[cp+uint32(8+i*4):cp+uint32(12+i*4)]))
}
argOff = nfree
}
for i, a := range rec.args {
setU32(&nf, uint8(0x10+(argOff+i)*4), a)
}
g.stack = append(g.stack, nf)
g.ip = m.Funcs[fid].CodeOffset
} else {
g.ip = ip + 3
}

case OpPanic:
g.panicking = true
g.panicVal = getU32(f, code[ip+1])
g.ip = uint16(len(code) - 3) // jump to OpUnwind

case OpRecover:
dst := code[ip+1]
if g.panicking {
g.panicking = false
if dst != 0 {
setU32(f, dst, g.panicVal)
}
g.panicVal = 0
} else if dst != 0 {
setU32(f, dst, 0)
}
g.ip = ip + 3

case OpUnwind:
if !g.panicking {
// Recovered! Return cleanly from the panicking frame with zero result
if len(g.stack) == 1 {
return nil
}
retIP := f.retIP
dst := f.dstSlot
g.stack = g.stack[:len(g.stack)-1]
if dst != 0 {
setU32(&g.stack[len(g.stack)-1], dst, 0)
}
g.ip = retIP
} else if len(f.defers) > 0 {
rec := f.defers[len(f.defers)-1]
f.defers = f.defers[:len(f.defers)-1]
var nf frame
nf.retIP = uint16(len(code) - 3) // return to OpUnwind
nf.dstSlot = 0
var fid uint16
argOff := 0
if rec.kind == 0 {
fid = uint16(rec.target)
} else {
cp := rec.target - heapBase
fid = uint16(binary.LittleEndian.Uint32(heap[cp : cp+4]))
nfree := int(binary.LittleEndian.Uint32(heap[cp+4 : cp+8]))
for i := 0; i < nfree; i++ {
setU32(&nf, uint8(0x10+i*4), binary.LittleEndian.Uint32(heap[cp+uint32(8+i*4):cp+uint32(12+i*4)]))
}
argOff = nfree
}
for i, a := range rec.args {
setU32(&nf, uint8(0x10+(argOff+i)*4), a)
}
g.stack = append(g.stack, nf)
g.ip = m.Funcs[fid].CodeOffset
} else {
if len(g.stack) == 1 {
return fmt.Errorf("unrecovered panic: %d", g.panicVal)
}
g.stack = g.stack[:len(g.stack)-1]
g.ip = uint16(len(code) - 3)
}
// Phase 9: Slices, io.EOF, and Standard "os" File I/O
case OpMakeSlice:
	ln := int(getI32(f, code[ip+2]))
	elemSz := int(code[ip+3])
	if ln < 0 { ln = 0 }
	dp := heapAlloc(ln * elemSz)
	hdr := heapAlloc(12)
	off := hdr - heapBase
	binary.LittleEndian.PutUint32(heap[off:off+4], dp)
	binary.LittleEndian.PutUint32(heap[off+4:off+8], uint32(ln))
	binary.LittleEndian.PutUint32(heap[off+8:off+12], uint32(ln))
	setU32(f, code[ip+1], hdr)
	g.ip = ip + 4
case OpSubSlice:
	srcHdr := getU32(f, code[ip+2]) - heapBase
	dp := binary.LittleEndian.Uint32(heap[srcHdr : srcHdr+4])
	capVal := binary.LittleEndian.Uint32(heap[srcHdr+8 : srcHdr+12])
	hi := uint32(getI32(f, code[ip+3]))
	hdr := heapAlloc(12)
	off := hdr - heapBase
	binary.LittleEndian.PutUint32(heap[off:off+4], dp)
	binary.LittleEndian.PutUint32(heap[off+4:off+8], hi)
	binary.LittleEndian.PutUint32(heap[off+8:off+12], capVal)
	setU32(f, code[ip+1], hdr)
	g.ip = ip + 4
case OpSubSliceLo:
	srcHdr := getU32(f, code[ip+2]) - heapBase
	dp := binary.LittleEndian.Uint32(heap[srcHdr : srcHdr+4])
	ln := binary.LittleEndian.Uint32(heap[srcHdr+4 : srcHdr+8])
	capVal := binary.LittleEndian.Uint32(heap[srcHdr+8 : srcHdr+12])
	lo := uint32(getI32(f, code[ip+3]))
	hdr := heapAlloc(12)
	off := hdr - heapBase
	binary.LittleEndian.PutUint32(heap[off:off+4], dp+lo)
	binary.LittleEndian.PutUint32(heap[off+4:off+8], ln-lo)
	binary.LittleEndian.PutUint32(heap[off+8:off+12], capVal-lo)
	setU32(f, code[ip+1], hdr)
	g.ip = ip + 4
case OpLoadEOF:
	setU32(f, code[ip+1], getEOF())
	g.ip = ip + 2
case OpOsReadFile:
	path := readStrObj(getU32(f, code[ip+2]))
	data, err := os.ReadFile(path)
	if err != nil {
		setU32(f, code[ip+1], makeTuple(0, makeErrObj(err.Error())))
	} else if len(data) > 4096 {
		setU32(f, code[ip+1], makeTuple(0, makeErrObj("file exceeds 4096-byte ReadFile limit")))
	} else {
		setU32(f, code[ip+1], makeTuple(makeStrObj(string(data)), 0))
	}
	g.ip = ip + 4
case OpOsWriteFile:
	path := readStrObj(getU32(f, code[ip+2]))
	data := []byte(readStrObj(getU32(f, code[ip+3])))
	err := os.WriteFile(path, data, 0644)
	if code[ip+1] != 0 {
		if err != nil { setU32(f, code[ip+1], makeErrObj(err.Error())) } else { setU32(f, code[ip+1], 0) }
	}
	g.ip = ip + 4
case OpOsOpenFile:
	path := readStrObj(getU32(f, code[ip+2]))
	nf := getU32(f, code[ip+3])
	var hflag int
	if (nf & NeoFlagWronly) != 0 { hflag |= os.O_WRONLY } else { hflag |= os.O_RDONLY }
	if (nf & NeoFlagCreate) != 0 { hflag |= os.O_CREATE }
	if (nf & NeoFlagTrunc)  != 0 { hflag |= os.O_TRUNC }
	if (nf & NeoFlagAppend) != 0 { hflag |= os.O_APPEND }
	slot := -1
	for i := range osFiles {
		if osFiles[i] == nil { slot = i; break }
	}
	if slot < 0 {
		setU32(f, code[ip+1], makeTuple(0, makeErrObj("too many open files")))
	} else {
		fp, err := os.OpenFile(path, hflag, 0644)
		if err != nil {
			setU32(f, code[ip+1], makeTuple(0, makeErrObj(err.Error())))
		} else {
			osFiles[slot] = fp
			setU32(f, code[ip+1], makeTuple(uint32(slot+1), 0))
		}
	}
	g.ip = ip + 4
case OpOsFileRead:
	fd := int(getU32(f, code[ip+2])) - 1
	bufHdr := getU32(f, code[ip+3]) - heapBase
	dp := binary.LittleEndian.Uint32(heap[bufHdr : bufHdr+4]) - heapBase
	ln := binary.LittleEndian.Uint32(heap[bufHdr+4 : bufHdr+8])
	if fd < 0 || fd >= len(osFiles) || osFiles[fd] == nil {
		setU32(f, code[ip+1], makeTuple(0, makeErrObj("invalid file descriptor")))
	} else {
		n, err := osFiles[fd].Read(heap[dp : dp+ln])
		var eh uint32
		if err == io.EOF {
			eh = getEOF()
		} else if err != nil {
			eh = makeErrObj(err.Error())
		}
		setU32(f, code[ip+1], makeTuple(uint32(n), eh))
	}
	g.ip = ip + 4
case OpOsFileWrite:
	fd := int(getU32(f, code[ip+2])) - 1
	data := []byte(readStrObj(getU32(f, code[ip+3])))
	if fd < 0 || fd >= len(osFiles) || osFiles[fd] == nil {
		setU32(f, code[ip+1], makeTuple(0, makeErrObj("invalid file descriptor")))
	} else {
		n, err := osFiles[fd].Write(data)
		var eh uint32
		if err != nil { eh = makeErrObj(err.Error()) }
		if code[ip+1] != 0 {
			setU32(f, code[ip+1], makeTuple(uint32(n), eh))
		}
	}
	g.ip = ip + 4
case OpOsFileClose:
	fd := int(getU32(f, code[ip+2])) - 1
	var eh uint32
	if fd < 0 || fd >= len(osFiles) || osFiles[fd] == nil {
		eh = makeErrObj("invalid file descriptor")
	} else {
		err := osFiles[fd].Close()
		osFiles[fd] = nil
		if err != nil { eh = makeErrObj(err.Error()) }
	}
	if code[ip+1] != 0 { setU32(f, code[ip+1], eh) }
	g.ip = ip + 4
case OpOsRemove:
	err := os.Remove(readStrObj(getU32(f, code[ip+2])))
	if code[ip+1] != 0 {
		if err != nil { setU32(f, code[ip+1], makeErrObj(err.Error())) } else { setU32(f, code[ip+1], 0) }
	}
	g.ip = ip + 4
case OpOsRename:
	err := os.Rename(readStrObj(getU32(f, code[ip+2])), readStrObj(getU32(f, code[ip+3])))
	if code[ip+1] != 0 {
		if err != nil { setU32(f, code[ip+1], makeErrObj(err.Error())) } else { setU32(f, code[ip+1], 0) }
	}
	g.ip = ip + 4
case OpOsMkdir:
	err := os.Mkdir(readStrObj(getU32(f, code[ip+2])), 0755)
	if code[ip+1] != 0 {
		if err != nil { setU32(f, code[ip+1], makeErrObj(err.Error())) } else { setU32(f, code[ip+1], 0) }
	}
	g.ip = ip + 4
case OpOsChdir:
	err := os.Chdir(readStrObj(getU32(f, code[ip+2])))
	if code[ip+1] != 0 {
		if err != nil { setU32(f, code[ip+1], makeErrObj(err.Error())) } else { setU32(f, code[ip+1], 0) }
	}
	g.ip = ip + 4
case OpOsGetwd:
	wd, err := os.Getwd()
	if err != nil {
		setU32(f, code[ip+1], makeTuple(0, makeErrObj(err.Error())))
	} else {
		setU32(f, code[ip+1], makeTuple(makeStrObj(wd), 0))
	}
	g.ip = ip + 2
default:
return fmt.Errorf("unknown opcode 0x%02X at $%04X", op, ip)
}
}
}
