package dispatch

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
)

// The JSON body of a dispatch becomes Runpod event.input. Read the keys used by
// each adapter from its AST so a contract change cannot silently reach a paid
// worker before failing.
func TestPayloadFieldsMatchTheRunpodAdapter(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	root, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}
	source := filepath.Join(root, "engine", "runpod_handler.py")
	if _, err := os.Stat(source); err != nil {
		t.Skipf("engine/runpod_handler.py not present: %v", err)
	}

	const script = `
import ast, json, sys
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
handlers = {}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in {"_pipeline", "_validation", "_media"}:
        keys = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Subscript) and isinstance(child.value, ast.Name) and child.value.id == "payload":
                if isinstance(child.slice, ast.Constant) and isinstance(child.slice.value, str):
                    keys.add(child.slice.value)
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr == "get":
                if isinstance(child.func.value, ast.Name) and child.func.value.id == "payload" and child.args:
                    if isinstance(child.args[0], ast.Constant) and isinstance(child.args[0].value, str):
                        keys.add(child.args[0].value)
        handlers[node.name] = sorted(keys)
print(json.dumps(handlers))
`
	out, err := exec.Command(python, "-c", script, source).CombinedOutput()
	if err != nil {
		t.Fatalf("could not read the handler signatures (%v): %s", err, out)
	}
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")

	var handlers map[string][]string
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &handlers); err != nil {
		t.Fatalf("unexpected output: %s", out)
	}
	if len(handlers) == 0 {
		t.Fatal("no adapters found in engine/runpod_handler.py")
	}

	// Two payload types, two families of handler. validate_upload takes a
	// different set from the pipeline handlers because it does different work,
	// and conflating them would send an inspection request that the worker
	// unpacks as a job.
	payloads := map[string][]string{
		"_pipeline":   jsonFields(t, Job{}),
		"_validation": jsonFields(t, ValidationTask{}),
		"_media":      jsonFields(t, MediaTask{}),
	}

	for name, params := range handlers {
		t.Run(name, func(t *testing.T) {
			sent, ok := payloads[name]
			if !ok {
				t.Fatalf("%s has no dispatch payload in Go — nothing can enqueue it", name)
			}
			want := append([]string(nil), params...)
			sort.Strings(want)
			if !reflect.DeepEqual(sent, want) {
				t.Errorf("the dispatch payload and the handler disagree\n"+
					" sent by go : %v\n %s takes: %v", sent, name, want)
			}
		})
	}
}

// jsonFields returns the JSON keys a payload serialises to, read off the
// struct tags so the test cannot drift from the type.
func jsonFields(t *testing.T, value any) []string {
	t.Helper()
	typ := reflect.TypeOf(value)
	names := make([]string, 0, typ.NumField())
	for i := range typ.NumField() {
		tag := typ.Field(i).Tag.Get("json")
		name, _, _ := strings.Cut(tag, ",")
		if name != "" && name != "-" {
			names = append(names, name)
		}
	}
	sort.Strings(names)
	return names
}
