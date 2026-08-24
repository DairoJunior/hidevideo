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

// The JSON body of a dispatch becomes the handler's keyword arguments. A
// parameter added to process_cpu / process_cuda / process_whisper that nothing
// sends arrives as a TypeError inside a worker container that has already been
// started and billed — long after the call that caused it returned 200.
//
// The signatures are read out of engine/beam_app.py with Python's ast rather
// than imported: beam_app needs the optional beam-client, which CI does not
// install, and a contract check that silently skips is not a check.
func TestJobFieldsMatchTheBeamHandlers(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	root, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}
	source := filepath.Join(root, "engine", "beam_app.py")
	if _, err := os.Stat(source); err != nil {
		t.Skipf("engine/beam_app.py not present: %v", err)
	}

	const script = `
import ast, json, sys
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
handlers = {}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name.startswith("process_"):
        args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
        handlers[node.name] = args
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
		t.Fatal("no process_* handlers found in engine/beam_app.py")
	}

	sent := jobJSONFields(t)
	for name, params := range handlers {
		t.Run(name, func(t *testing.T) {
			want := append([]string(nil), params...)
			sort.Strings(want)
			if !reflect.DeepEqual(sent, want) {
				t.Errorf("the dispatch payload and the handler disagree\n"+
					" sent by go : %v\n %s takes: %v", sent, name, want)
			}
		})
	}
}

// jobJSONFields returns the JSON keys a dispatched Job serialises to, read off
// the struct tags so the test cannot drift from the type.
func jobJSONFields(t *testing.T) []string {
	t.Helper()
	typ := reflect.TypeOf(Job{})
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
