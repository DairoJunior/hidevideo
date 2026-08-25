package labels

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"testing"
)

// samples are the shapes that actually break a masking implementation:
// overlapping names where the longer one must win, a name embedded in a
// sentence, mixed case, names used as object keys, and nesting.
var samples = []any{
	"CLIP ViT-B/32",
	"CLIP RN50",
	"clip",
	"CLIP",
	"YOLOv8n detectou 3 objetos",
	"Executando PGD contra YOLOv8n e CLIP ViT-B/32",
	"ResNet50/ResNet34/ResNet18",
	"EfficientNet-B0",
	"Speech-to-Text via Whisper",
	"nada a mascarar aqui",
	"",
	map[string]any{
		"YOLOv8n":     map[string]any{"score": 0.91, "method": "PGD"},
		"CLIP":        []any{"ViT-B/32", "RN50"},
		"whisper":     nil,
		"plain_key":   true,
		"nested_list": []any{map[string]any{"ArcFace": "CosFace"}, 42.0, "uap"},
	},
	[]any{"FGSM", "fgsm", "UAP", "uap", map[string]any{"DBNet": "EAST"}},
	map[string]any{"count": 3.0, "ok": false, "missing": nil},
}

// The property that matters: after masking, no real name survives anywhere in
// the serialised output — not in a value, not in a key.
func TestSanitizeLeavesNoRealName(t *testing.T) {
	raw, err := json.Marshal(Sanitize(samples, false))
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	for _, entry := range labelsInPythonOrder {
		if strings.Contains(string(raw), entry.real) {
			t.Errorf("%q survived masking: %s", entry.real, raw)
		}
	}
}

// Longest-first ordering is the whole reason the table is a slice: masking
// "CLIP" before "CLIP ViT-B/32" would turn a precise name into "Modelo B
// ViT-B/32" and leak the variant.
func TestLongerNamesAreMaskedFirst(t *testing.T) {
	for input, want := range map[string]string{
		"CLIP ViT-B/32": "Modelo B",
		"CLIP RN50":     "Modelo B",
		"ViT-B/32":      "Modelo B",
		"YOLOv8n":       "Modelo A",
		"YOLOv8":        "Modelo A",
		"YOLO":          "Modelo A",
	} {
		if got := MaskString(input); got != want {
			t.Errorf("MaskString(%q) = %q, want %q", input, got, want)
		}
	}
}

// Admins are the exception the whole design is built around: they debug the
// pipeline and need the real names.
func TestAdminsSeeEverything(t *testing.T) {
	value := map[string]any{"YOLOv8n": "PGD"}
	got, ok := Sanitize(value, true).(map[string]any)
	if !ok || got["YOLOv8n"] != "PGD" {
		t.Errorf("an admin got a masked payload: %v", got)
	}
}

func TestProgress(t *testing.T) {
	cases := []struct {
		percent int
		want    string
	}{
		{-10, "Preparando o vídeo"},
		{0, "Preparando o vídeo"},
		{9, "Preparando o vídeo"},
		{10, "Limpando o vídeo"},
		{24, "Limpando o vídeo"},
		{25, "Criando informações de proteção"},
		{40, "Inserindo elementos de proteção"},
		{55, "Removendo informações sensíveis"},
		{70, "Blindando o vídeo contra análise"},
		{90, "Finalizando o vídeo"},
		{100, "Finalizando o vídeo"},
		{999, "Finalizando o vídeo"},
	}
	for _, tc := range cases {
		stage, message := Progress(tc.percent, "PGD step 4/20", "atacando YOLOv8n", false)
		if stage != tc.want || message != tc.want {
			t.Errorf("Progress(%d) = (%q, %q), want %q", tc.percent, stage, message, tc.want)
		}
	}

	// The real stage text is exactly what a non-admin must not see, so an
	// admin getting it back unchanged is also part of the contract.
	stage, message := Progress(40, "PGD step 4/20", "atacando YOLOv8n", true)
	if stage != "PGD step 4/20" || message != "atacando YOLOv8n" {
		t.Errorf("admin progress was masked: (%q, %q)", stage, message)
	}
}

// The masking table is duplicated across two languages, and a name present in
// one but not the other is a leak on whichever stack is missing it. This runs
// both implementations over the same inputs and compares.
func TestSanitizeMatchesPython(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	repoRoot, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}

	payload, err := json.Marshal(samples)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}

	script := `
import sys, json
sys.path.insert(0, sys.argv[1])
try:
    from backend.auth import labels
except Exception as exc:
    print(json.dumps({"skip": f"{type(exc).__name__}: {exc}"})); raise SystemExit(0)
value = json.loads(sys.argv[2])
print(json.dumps({
    "masked": labels.sanitize_value(value),
    # Every real name run through the single-string masker, so a divergence
    # names the exact entry rather than just "the structures differ".
    "strings": {name: labels._mask_string(name) for name in labels.LABELS},
    "progress": [labels.progress_for_user(percent=p, stage="s", message="m", user=None)["stage"]
                 for p in range(-5, 105)],
}))
`
	out, err := exec.Command(python, "-c", script, repoRoot, string(payload)).CombinedOutput()
	if err != nil {
		t.Skipf("python could not run the check (%v): %s", err, out)
	}
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	var result struct {
		Skip     string            `json:"skip"`
		Masked   any               `json:"masked"`
		Strings  map[string]string `json:"strings"`
		Progress []string          `json:"progress"`
	}
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &result); err != nil {
		t.Skipf("unexpected python output: %s", out)
	}
	if result.Skip != "" {
		t.Skipf("python backend not importable: %s", result.Skip)
	}

	// Compare through JSON on both sides so the two are judged on what a
	// client would actually receive.
	mine, err := json.Marshal(Sanitize(samples, false))
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	theirs, err := json.Marshal(result.Masked)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var a, b any
	if err := json.Unmarshal(mine, &a); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if err := json.Unmarshal(theirs, &b); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if !reflect.DeepEqual(a, b) {
		t.Errorf("masked structures differ:\n go     %s\n python %s", mine, theirs)
	}

	if len(result.Strings) != len(labelsInPythonOrder) {
		t.Errorf("label table size: go has %d entries, python has %d — a name in one and not "+
			"the other leaks on that stack", len(labelsInPythonOrder), len(result.Strings))
	}
	for name, want := range result.Strings {
		if got := MaskString(name); got != want {
			t.Errorf("MaskString(%q) = %q, python says %q", name, got, want)
		}
	}

	for i, want := range result.Progress {
		percent := i - 5
		if got, _ := Progress(percent, "s", "m", false); got != want {
			t.Errorf("Progress(%d) = %q, python says %q", percent, got, want)
		}
	}
}

// Result payloads are decoded with UseNumber so their numbers survive
// round-tripping. Masking must leave those alone rather than treating them as
// text — json.Number is a named string type, and a type switch that got this
// wrong would silently rewrite numeric data.
func TestSanitizeLeavesJSONNumbersIntact(t *testing.T) {
	decoder := json.NewDecoder(strings.NewReader(
		`{"YOLOv8n":{"confidence":0.0,"frames":10,"bytes":9007199254740993,"note":"PGD"}}`))
	decoder.UseNumber()
	var payload map[string]any
	if err := decoder.Decode(&payload); err != nil {
		t.Fatalf("decode: %v", err)
	}

	encoded, err := json.Marshal(Sanitize(payload, false))
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	want := `{"Modelo A":{"bytes":9007199254740993,"confidence":0.0,"frames":10,"note":"Método 1"}}`
	if string(encoded) != want {
		t.Errorf("got  %s\nwant %s", encoded, want)
	}
}

// The public error table is a security control split across two languages, and
// the two stacks answer the same routes during the cutover — a reason that is a
// fixed sentence on one and a diagnostic on the other means a user learns more
// by being served by one of them.
//
// Read out of labels.py rather than copied, for the same reason
// webapp/scripts/check-bundle.mjs reads the denylist from there: a key added on
// one side and not the other is exactly the drift this exists to catch.
func TestPublicErrorMessagesMatchPython(t *testing.T) {
	source, err := os.ReadFile(filepath.Join("..", "..", "..", "backend", "auth", "labels.py"))
	if err != nil {
		t.Skipf("labels.py not readable: %v", err)
	}

	block := regexp.MustCompile(`(?s)PUBLIC_ERROR_MESSAGES = \{(.*?)\n\}`).FindSubmatch(source)
	if block == nil {
		t.Fatal("PUBLIC_ERROR_MESSAGES not found in labels.py")
	}
	// Keys only: the wording is Portuguese prose with line continuations, and
	// pinning it here would make every copy edit a Go test failure. The key set
	// is what decides whether a reason gets a specific message at all.
	keys := regexp.MustCompile(`"([a-z_]+)":`).FindAllSubmatch(block[1], -1)
	if len(keys) == 0 {
		t.Fatal("no keys parsed out of PUBLIC_ERROR_MESSAGES")
	}

	python := map[string]bool{}
	for _, match := range keys {
		python[string(match[1])] = true
	}

	for key := range python {
		if _, ok := PublicErrorMessages[key]; !ok {
			t.Errorf("%q has a specific message in Python and a generic one here", key)
		}
	}
	for key := range PublicErrorMessages {
		if !python[key] {
			t.Errorf("%q is public here but not in Python", key)
		}
	}
}

// An admin is the exception the whole table exists around.
func TestErrorForUser(t *testing.T) {
	const diagnostic = "model_artifact_missing:yolov8n.pt"

	if got := ErrorForUser(diagnostic, true); got != diagnostic {
		t.Errorf("an admin got %q", got)
	}
	if got := ErrorForUser(diagnostic, false); got != genericFailure {
		t.Errorf("a regular user got %q, want the generic message", got)
	}
	if got := ErrorForUser("content_policy_blocked", false); got != PublicErrorMessages["content_policy_blocked"] {
		t.Errorf("a whitelisted reason gave %q", got)
	}
	// Masking is not enough on its own, which is the point of the change: the
	// masked form still names the failure mode.
	if strings.Contains(ErrorForUser(diagnostic, false), "model_artifact_missing") {
		t.Error("the reason survived into a regular user's message")
	}
}
