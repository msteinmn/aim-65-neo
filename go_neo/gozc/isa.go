package main

import (
"bytes"
"encoding/binary"
"fmt"
"math"
)

const (
OpHalt       uint8 = 0x00
OpLoadI16    uint8 = 0x01 // [op][Ra][lo][hi]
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

// Phase 4: Heap, Structs, Slices, Strings
OpAlloc        uint8 = 0x60 // [op][Ra][sz_lo][sz_hi]
OpLoad32       uint8 = 0x61 // [op][Ra][Rb]
OpStore32      uint8 = 0x62 // [op][Ra][Rb]  (*Ra = Rb)
OpLoad8        uint8 = 0x63 // [op][Ra][Rb]
OpStore8       uint8 = 0x64 // [op][Ra][Rb]  (*Ra = byte(Rb))
OpFieldAddr    uint8 = 0x65 // [op][Ra][Rb][off8]
OpIndexAddr1   uint8 = 0x66 // [op][Ra][Rb][Rc] (Ra = Rb + Rc)
OpIndexAddr4   uint8 = 0x67 // [op][Ra][Rb][Rc] (Ra = Rb + Rc*4)
OpSliceFromArr uint8 = 0x68 // [op][Ra][Rb][len8]
OpLen          uint8 = 0x69 // [op][Ra][Rb]
OpLoadStr      uint8 = 0x6A // [op][Ra][cid_lo][cid_hi]
OpStrToBytes   uint8 = 0x6B // [op][Ra][Rb]
OpBytesToStr   uint8 = 0x6C // [op][Ra][Rb]
OpPrintStr     uint8 = 0x6D // [op][Ra]

	// Phase 5: Goroutines & Channels
	OpMakeChan     uint8 = 0x70 // [op][Ra][capSlot]
	OpGo           uint8 = 0x71 // [op][argc][fid_lo][fid_hi][arg0...]
	OpChanSend     uint8 = 0x72 // [op][chSlot][valSlot]
	OpChanRecv     uint8 = 0x73 // [op][dstSlot][chSlot]

	// Phase 7A: Hash Maps
	OpMakeMap      uint8 = 0x74 // [op][Ra][keyKind]
	OpMapSet       uint8 = 0x75 // [op][mapSlot][keySlot][valSlot]
	OpMapGet       uint8 = 0x76 // [op][dstSlot][mapSlot][keySlot]
	OpMapGetOk     uint8 = 0x77 // [op][dstSlot][mapSlot][keySlot]
	OpMapDelete    uint8 = 0x78 // [op][mapSlot][keySlot]

	// Phase 7B: Closures & Interfaces
	OpMakeClosure  uint8 = 0x79 // [op][dst][fid_lo][fid_hi][nfree][fv0...]
	OpCallClosure  uint8 = 0x7A // [op][dst][closSlot][argc][arg0...]
	OpMakeIface    uint8 = 0x7B // [op][dst][valSlot][tid_lo][tid_hi]
	OpCallIface    uint8 = 0x7C // [op][dst][ifaceSlot][mname_lo][mname_hi][argc][arg0...]
	OpTypeAssert   uint8 = 0x7D // [op][dst][ifaceSlot][tid_lo][tid_hi]
	OpTypeAssertOk uint8 = 0x7E // [op][dst][ifaceSlot][tid_lo][tid_hi]

	// Phase 7C: Defer, Panic, Recover
	OpDefer        uint8 = 0x80 // [op][kind][target_lo][target_hi][argc][arg0...]
	OpRunDefers    uint8 = 0x81 // [op][0][0]
	OpPanic        uint8 = 0x82 // [op][valSlot][0]
	OpRecover      uint8 = 0x83 // [op][dstSlot][0]
	OpUnwind       uint8 = 0x84 // [op][0][0]
	OpYield        uint8 = 0x85 // [op][0][0]

	// Phase 9: Slices, io.EOF, and Standard "os" File I/O
	OpMakeSlice    uint8 = 0x86 // [op][dst][lenSlot][elemSize]
	OpSubSlice     uint8 = 0x87 // [op][dst][srcSlot][hiSlot]
	OpSubSliceLo   uint8 = 0x88 // [op][dst][srcSlot][loSlot]
	OpLoadEOF      uint8 = 0x89 // [op][dst]

	OpOsReadFile   uint8 = 0x90 // [op][dst][pathSlot][0]
	OpOsWriteFile  uint8 = 0x91 // [op][dst][pathSlot][dataSlot]
	OpOsOpenFile   uint8 = 0x92 // [op][dst][pathSlot][flagSlot]
	OpOsFileRead   uint8 = 0x93 // [op][dst][fdSlot][bufSlot]
	OpOsFileWrite  uint8 = 0x94 // [op][dst][fdSlot][bufOrStrSlot]
	OpOsFileClose  uint8 = 0x95 // [op][dst][fdSlot][0]
	OpOsRemove     uint8 = 0x96 // [op][dst][pathSlot][0]
	OpOsRename     uint8 = 0x97 // [op][dst][oldSlot][newSlot]
	OpOsMkdir      uint8 = 0x98 // [op][dst][pathSlot][0]
	OpOsChdir      uint8 = 0x99 // [op][dst][pathSlot][0]
	OpOsGetwd      uint8 = 0x9A // [op][dst]
)

// Portable Go-NEO os.OpenFile flag bits (host-independent)
const (
	NeoFlagWronly uint32 = 0x01
	NeoFlagRdwr   uint32 = 0x02
	NeoFlagCreate uint32 = 0x04
	NeoFlagTrunc  uint32 = 0x08
	NeoFlagAppend uint32 = 0x10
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
totalSize := headerSize + cpool.Len() + len(m.Funcs)*16 + len(m.Bytecode)
if totalSize > 65535 {
	return nil, fmt.Errorf("GOZ module size %d bytes exceeds 65535-byte Bank 1 limit", totalSize)
}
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
out.Write(make([]byte, 12))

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

cp := data[cpOff : cpOff+cpSize]
for i := 0; i < len(cp); {
tag := cp[i]
ln := binary.LittleEndian.Uint16(cp[i+1 : i+3])
payload := make([]byte, ln)
copy(payload, cp[i+3:i+3+int(ln)])
m.Consts = append(m.Consts, ConstEntry{Tag: tag, Payload: payload})
i += 3 + int(ln)
}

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
fmt.Fprintf(&b, "  [%d] INT32   %d\n", i, int32(binary.LittleEndian.Uint32(c.Payload)))
case TagFloat32:
fmt.Fprintf(&b, "  [%d] FLOAT32 %g\n", i, math.Float32frombits(binary.LittleEndian.Uint32(c.Payload)))
case TagString:
fmt.Fprintf(&b, "  [%d] STRING  %q\n", i, string(c.Payload))
}
}
fmt.Fprintf(&b, "\nFunctions:\n")
for i, f := range m.Funcs {
fmt.Fprintf(&b, "  [%d] %-16s off=$%04X frame=%dB params=%d ptrMask=0x%016X\n",
i, m.ConstString(f.NameConstID), f.CodeOffset, f.FrameBytes, f.ParamCount, f.PtrMask)
}
return b.String()
}
