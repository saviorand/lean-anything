//go:build leananything

// Runs the original Go for lean-anything. Standard library only.
//
// lean-anything copies this file next to a generated functions.go, which imports the original's
// package and lists the functions of the unit, and builds both with `-tags leananything` from the
// original's module, so the package's imports resolve as they do in its own build. The build tag
// keeps `go build ./...` and `go vet ./...` of the module away from it.
//
// It speaks the protocol of driver.py: one JSON request per line on standard input, one answer
// per line on standard output, values tagged as in wire.py. Types come from the functions
// themselves:
//
//	int, int8 ... int64, uint8 ... uint64   int, with its width (int is 64 bits)
//	float64                                 float
//	string                                  str (a string that is not UTF-8 cannot travel)
//	[]byte                                  bytes
//	[]T                                     list
//	map[K]V                                 dict, with its keys sorted (Go's map order is random)
//	*T                                      optional (nil is none)
//
// A last result of type error is how the function fails: a non-nil error travels as an exception
// whose type is "error" for errors.New and fmt.Errorf, or the error's own type (strconv.NumError),
// and whose message is err.Error(). A panic travels as an exception of type "panic".
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

type obj = map[string]any

const canonicalNaN = "7ff8000000000000"

var (
	proto     *os.File
	errorType = reflect.TypeOf((*error)(nil)).Elem()
	root      = flag.String("root", ".", "")
	source    = flag.String("source", "", "")
	_         = flag.String("unit", "", "")
)

type unencodable struct{ why string }

func (u unencodable) Error() string { return u.why }

// Types ------------------------------------------------------------------------------------------

func intType(bits int, signed bool) obj { return obj{"t": "int", "bits": bits, "signed": signed} }

func typeExpr(t reflect.Type) obj {
	switch t.Kind() {
	case reflect.Bool:
		return obj{"t": "bool"}
	case reflect.Int:
		return intType(strconv.IntSize, true)
	case reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
		return intType(t.Bits(), true)
	case reflect.Uint:
		return intType(strconv.IntSize, false)
	case reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		return intType(t.Bits(), false)
	case reflect.Float64:
		return obj{"t": "float"}
	case reflect.String:
		return obj{"t": "str"}
	case reflect.Slice:
		if t.Elem().Kind() == reflect.Uint8 {
			return obj{"t": "bytes"}
		}
		return obj{"t": "list", "of": typeExpr(t.Elem())}
	case reflect.Map:
		return obj{"t": "dict", "key": typeExpr(t.Key()), "value": typeExpr(t.Elem())}
	case reflect.Pointer:
		return obj{"t": "optional", "of": typeExpr(t.Elem())}
	}
	return obj{"t": "unsupported", "why": "a Go " + t.String()}
}

// results splits a function's results into its values and whether the last one is an error.
func results(t reflect.Type) ([]reflect.Type, bool) {
	var out []reflect.Type
	for i := 0; i < t.NumOut(); i++ {
		out = append(out, t.Out(i))
	}
	if len(out) > 0 && out[len(out)-1] == errorType {
		return out[:len(out)-1], true
	}
	return out, false
}

func returnsExpr(values []reflect.Type) obj {
	switch len(values) {
	case 0:
		return obj{"t": "none"}
	case 1:
		return typeExpr(values[0])
	}
	var parts []any
	for _, v := range values {
		parts = append(parts, typeExpr(v))
	}
	return obj{"t": "tuple", "of": parts}
}

// Values -----------------------------------------------------------------------------------------

func decode(d any, t reflect.Type) (reflect.Value, error) {
	m, ok := d.(map[string]any)
	if !ok || len(m) != 1 {
		return reflect.Value{}, fmt.Errorf("not a tagged value: %v", d)
	}
	var tag string
	var x any
	for tag, x = range m {
	}
	if t.Kind() == reflect.Pointer {
		if tag == "none" {
			return reflect.Zero(t), nil
		}
		e, err := decode(d, t.Elem())
		if err != nil {
			return e, err
		}
		p := reflect.New(t.Elem())
		p.Elem().Set(e)
		return p, nil
	}
	v := reflect.New(t).Elem()
	switch tag {
	case "none":
		switch t.Kind() {
		case reflect.Slice, reflect.Map, reflect.Interface:
			return v, nil
		}
	case "int":
		s, _ := x.(string)
		switch t.Kind() {
		case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
			n, err := strconv.ParseInt(s, 10, t.Bits())
			if err != nil {
				return v, unencodable{fmt.Sprintf("the int %s, which a Go %s cannot hold", s, t)}
			}
			v.SetInt(n)
			return v, nil
		case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
			n, err := strconv.ParseUint(s, 10, t.Bits())
			if err != nil {
				return v, unencodable{fmt.Sprintf("the int %s, which a Go %s cannot hold", s, t)}
			}
			v.SetUint(n)
			return v, nil
		}
	case "float":
		if t.Kind() == reflect.Float64 {
			b, err := strconv.ParseUint(x.(string), 16, 64)
			if err != nil {
				return v, err
			}
			v.SetFloat(math.Float64frombits(b))
			return v, nil
		}
	case "bool":
		if t.Kind() == reflect.Bool {
			v.SetBool(x.(bool))
			return v, nil
		}
	case "str":
		if t.Kind() == reflect.String {
			v.SetString(x.(string))
			return v, nil
		}
	case "bytes":
		if t.Kind() == reflect.Slice && t.Elem().Kind() == reflect.Uint8 {
			b, err := hex.DecodeString(x.(string))
			if err != nil {
				return v, err
			}
			return reflect.ValueOf(b).Convert(t), nil
		}
	case "list", "tuple":
		if t.Kind() == reflect.Slice {
			items := x.([]any)
			s := reflect.MakeSlice(t, len(items), len(items))
			for i, item := range items {
				e, err := decode(item, t.Elem())
				if err != nil {
					return v, err
				}
				s.Index(i).Set(e)
			}
			return s, nil
		}
	case "dict":
		if t.Kind() == reflect.Map {
			pairs := x.([]any)
			mv := reflect.MakeMapWithSize(t, len(pairs))
			for _, p := range pairs {
				kv := p.([]any)
				k, err := decode(kv[0], t.Key())
				if err != nil {
					return v, err
				}
				e, err := decode(kv[1], t.Elem())
				if err != nil {
					return v, err
				}
				mv.SetMapIndex(k, e)
			}
			return mv, nil
		}
	}
	return v, fmt.Errorf("a %s value cannot be a Go %s", tag, t)
}

func encode(v reflect.Value) (any, error) {
	switch v.Kind() {
	case reflect.Bool:
		return obj{"bool": v.Bool()}, nil
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
		return obj{"int": strconv.FormatInt(v.Int(), 10)}, nil
	case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		return obj{"int": strconv.FormatUint(v.Uint(), 10)}, nil
	case reflect.Float64:
		f := v.Float()
		if math.IsNaN(f) {
			return obj{"float": canonicalNaN}, nil
		}
		return obj{"float": fmt.Sprintf("%016x", math.Float64bits(f))}, nil
	case reflect.String:
		if !utf8.ValidString(v.String()) {
			return nil, unencodable{"a string that is not valid UTF-8"}
		}
		return obj{"str": v.String()}, nil
	case reflect.Slice:
		if v.Type().Elem().Kind() == reflect.Uint8 {
			return obj{"bytes": hex.EncodeToString(v.Bytes())}, nil
		}
		items := make([]any, v.Len())
		for i := range items {
			e, err := encode(v.Index(i))
			if err != nil {
				return nil, err
			}
			items[i] = e
		}
		return obj{"list": items}, nil
	case reflect.Map:
		type pair struct {
			key  string
			k, e any
		}
		var pairs []pair
		iter := v.MapRange()
		for iter.Next() {
			k, err := encode(iter.Key())
			if err != nil {
				return nil, err
			}
			e, err := encode(iter.Value())
			if err != nil {
				return nil, err
			}
			kj, _ := json.Marshal(k)
			pairs = append(pairs, pair{string(kj), k, e})
		}
		sort.Slice(pairs, func(i, j int) bool { return pairs[i].key < pairs[j].key })
		items := make([]any, len(pairs))
		for i, p := range pairs {
			items[i] = []any{p.k, p.e}
		}
		return obj{"dict": items}, nil
	case reflect.Pointer:
		if v.IsNil() {
			return obj{"none": nil}, nil
		}
		return encode(v.Elem())
	}
	return nil, unencodable{"a Go " + v.Type().String()}
}

func errorKind(err error) string {
	t := reflect.TypeOf(err).String()
	switch t {
	case "*errors.errorString", "*fmt.wrapError", "*fmt.wrapErrors", "*errors.joinError":
		return "error"
	}
	return strings.TrimPrefix(t, "*")
}

// The original -----------------------------------------------------------------------------------

func lookup(name string) (reflect.Value, error) {
	f, ok := functions[name]
	if !ok {
		return reflect.Value{}, fmt.Errorf("%s has no function %s in this build", packagePath, name)
	}
	return reflect.ValueOf(f), nil
}

func paramNames(name string) []string {
	fset := token.NewFileSet()
	file, err := parser.ParseFile(fset, *source, nil, parser.SkipObjectResolution)
	if err != nil {
		return nil
	}
	for _, decl := range file.Decls {
		fd, ok := decl.(*ast.FuncDecl)
		if !ok || fd.Recv != nil || fd.Name.Name != name {
			continue
		}
		var names []string
		for _, field := range fd.Type.Params.List {
			if len(field.Names) == 0 {
				names = append(names, "")
			}
			for _, n := range field.Names {
				names = append(names, n.Name)
			}
		}
		return names
	}
	return nil
}

func signature(name string) (obj, error) {
	fn, err := lookup(name)
	if err != nil {
		return nil, err
	}
	t := fn.Type()
	names := paramNames(name)
	var params []any
	for i := 0; i < t.NumIn(); i++ {
		pname := fmt.Sprintf("arg%d", i)
		if i < len(names) && names[i] != "" && names[i] != "_" {
			pname = names[i]
		}
		kind := "POSITIONAL_OR_KEYWORD"
		if t.IsVariadic() && i == t.NumIn()-1 {
			kind = "VAR_POSITIONAL"
		}
		params = append(params, obj{"name": pname, "kind": kind, "type": typeExpr(t.In(i))})
	}
	values, fails := results(t)
	return obj{"params": params, "returns": returnsExpr(values), "raises": fails, "file": *source}, nil
}

func encodeAll(args []reflect.Value) string {
	var out []any
	for _, a := range args {
		e, err := encode(a)
		if err != nil {
			return "unencodable"
		}
		out = append(out, e)
	}
	b, _ := json.Marshal(out)
	return string(b)
}

func call(req obj) (obj, error) {
	fn, err := lookup(req["fn"].(string))
	if err != nil {
		return nil, err
	}
	t := fn.Type()
	raw, _ := req["args"].([]any)
	if len(raw) != t.NumIn() || t.IsVariadic() {
		return nil, fmt.Errorf("%s takes %d arguments, got %d", req["fn"], t.NumIn(), len(raw))
	}
	args := make([]reflect.Value, len(raw))
	for i, a := range raw {
		v, err := decode(a, t.In(i))
		var u unencodable
		if errors.As(err, &u) {
			return obj{"unencodable": u.why}, nil
		}
		if err != nil {
			return nil, err
		}
		args[i] = v
	}
	before := encodeAll(args)

	r, w, _ := os.Pipe()
	printed := make(chan []byte)
	go func() { b, _ := io.ReadAll(r); printed <- b }()
	os.Stdout = w
	out, panicked := func() (out []reflect.Value, panicked any) {
		defer func() { panicked = recover() }()
		return fn.Call(args), nil
	}()
	os.Stdout = os.Stderr
	w.Close()
	stdout := <-printed

	var answer obj
	values, fails := results(t)
	switch {
	case panicked != nil:
		answer = obj{"raise": obj{"type": "panic", "message": fmt.Sprint(panicked)}}
	case fails && !out[len(out)-1].IsNil():
		e := out[len(out)-1].Interface().(error)
		answer = obj{"raise": obj{"type": errorKind(e), "message": e.Error()}}
	default:
		var result any
		var err error
		switch len(values) {
		case 0:
			result = obj{"none": nil}
		case 1:
			result, err = encode(out[0])
		default:
			var parts []any
			for i := range values {
				var e any
				if e, err = encode(out[i]); err != nil {
					break
				}
				parts = append(parts, e)
			}
			result = obj{"tuple": parts}
		}
		var u unencodable
		if errors.As(err, &u) {
			answer = obj{"unencodable": u.why}
		} else if err != nil {
			return nil, err
		} else {
			answer = obj{"ok": result}
		}
	}
	if encodeAll(args) != before {
		answer["mutated"] = true
	}
	if len(stdout) > 0 {
		answer["stdout"] = string(stdout)
	}
	return answer, nil
}

func fingerprints() obj {
	out := obj{}
	dir := filepath.Dir(*source)
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		n := e.Name()
		if e.IsDir() || !strings.HasSuffix(n, ".go") || strings.HasSuffix(n, "_test.go") {
			continue
		}
		b, err := os.ReadFile(filepath.Join(dir, n))
		if err != nil {
			continue
		}
		rel, err := filepath.Rel(*root, filepath.Join(dir, n))
		if err != nil {
			rel = n
		}
		sum := sha256.Sum256(b)
		out[filepath.ToSlash(rel)] = hex.EncodeToString(sum[:])
	}
	return out
}

func handle(req obj) (obj, error) {
	switch req["op"] {
	case "hello":
		return obj{"runtime": "Go " + strings.TrimPrefix(runtime.Version(), "go"), "module": packagePath,
			"files": fingerprints()}, nil
	case "signature":
		return signature(req["fn"].(string))
	case "call":
		return call(req)
	}
	return obj{"protocol_error": fmt.Sprintf("unknown op %v", req["op"])}, nil
}

func send(v any) {
	b, _ := json.Marshal(v)
	proto.Write(append(b, '\n'))
}

func main() {
	flag.Parse()
	proto = os.Stdout
	os.Stdout = os.Stderr
	send(obj{"ready": true})
	in := bufio.NewReaderSize(os.Stdin, 1<<20)
	for {
		line, err := in.ReadBytes('\n')
		if len(bytes.TrimSpace(line)) > 0 {
			var req obj
			var answer obj
			if jerr := json.Unmarshal(line, &req); jerr != nil {
				answer = obj{"protocol_error": jerr.Error()}
			} else if a, herr := handle(req); herr != nil {
				answer = obj{"protocol_error": herr.Error()}
			} else {
				answer = a
			}
			send(answer)
		}
		if err != nil {
			return
		}
	}
}
