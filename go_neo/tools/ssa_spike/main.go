package main

import (
	"fmt"
	"go/types"
	"log"
	"os"
	"sort"

	"golang.org/x/tools/go/packages"
	"golang.org/x/tools/go/ssa"
	"golang.org/x/tools/go/ssa/ssautil"
)

func isPointerLike(t types.Type) bool {
	switch t.Underlying().(type) {
	case *types.Pointer, *types.Slice, *types.Map, *types.Chan, *types.Signature:
		return true
	case *types.Basic:
		return t.Underlying().(*types.Basic).Kind() == types.String
	default:
		return false
	}
}

func inspectFunc(fn *ssa.Function) {
	fmt.Printf("=== func %s ===\n", fn.Name())
	slot := uint8(0x10)
	var ptrMask uint64
	phiCount := 0

	assign := func(name string, t types.Type) {
		idx := (slot - 0x10) / 4
		if isPointerLike(t) && idx < 64 {
			ptrMask |= (1 << idx)
		}
		fmt.Printf("  slot $%02X: %-12s (%s)\n", slot, name, t.String())
		slot += 4
	}

	for _, p := range fn.Params {
		assign(p.Name(), p.Type())
	}
	for _, b := range fn.Blocks {
		fmt.Printf("  block B%d (%s):\n", b.Index, b.Comment)
		for _, instr := range b.Instrs {
			if _, ok := instr.(*ssa.Phi); ok {
				phiCount++
			}
			if val, ok := instr.(ssa.Value); ok {
				assign(val.Name(), val.Type())
			}
			fmt.Printf("    %T: %s\n", instr, instr.String())
		}
	}
	fmt.Printf("  SUMMARY: slots=%d (%d bytes), phis=%d, ptrMask=0x%016X\n\n",
		(slot-0x10)/4, slot-0x10, phiCount, ptrMask)
}

func main() {
	if len(os.Args) < 2 {
		log.Fatalf("usage: %s <file.go>", os.Args[0])
	}
	cfg := &packages.Config{
		Mode: packages.NeedName | packages.NeedFiles | packages.NeedSyntax |
			packages.NeedTypes | packages.NeedTypesInfo | packages.NeedDeps,
	}
	pkgs, err := packages.Load(cfg, os.Args[1])
	if err != nil || packages.PrintErrors(pkgs) > 0 {
		log.Fatal("failed to load Go source")
	}

	prog, ssaPkgs := ssautil.AllPackages(pkgs, ssa.SanityCheckFunctions)
	prog.Build()

	mainPkg := ssaPkgs[0]
	var names []string
	for name, mem := range mainPkg.Members {
		if _, ok := mem.(*ssa.Function); ok {
			names = append(names, name)
		}
	}
	sort.Strings(names)
	for _, name := range names {
		fn := mainPkg.Members[name].(*ssa.Function)
		if fn.Blocks != nil {
			inspectFunc(fn)
		}
	}
}
