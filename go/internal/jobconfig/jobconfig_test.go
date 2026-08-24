package jobconfig

import (
	"encoding/json"
	"errors"
	"math"
	"os"
	"reflect"
	"testing"
)

type contract struct {
	Fields []struct {
		Name      string   `json:"name"`
		Type      string   `json:"type"`
		Required  bool     `json:"required"`
		Default   any      `json:"default"`
		Pattern   string   `json:"pattern"`
		GE        *float64 `json:"ge"`
		LE        *float64 `json:"le"`
		MinLength *int     `json:"min_length"`
		MaxLength *int     `json:"max_length"`
	} `json:"fields"`
}

// The table in table.go is a hand-written copy of a sixty-field pydantic
// model, and several of its bounds are cost controls on a GPU billed by the
// second. This is what makes copying it safe: every field, type, default and
// bound is compared against what the model actually declares.
func TestTableMatchesTheProcessRequestModel(t *testing.T) {
	raw, err := os.ReadFile("testdata/fields.json")
	if err != nil {
		t.Fatalf("read contract: %v", err)
	}
	var want contract
	if err := json.Unmarshal(raw, &want); err != nil {
		t.Fatalf("parse contract: %v", err)
	}
	if len(want.Fields) == 0 {
		t.Fatal("the contract fixture is empty")
	}

	if len(fields) != len(want.Fields) {
		t.Errorf("field count: go has %d, python has %d", len(fields), len(want.Fields))
	}
	mine := make(map[string]field, len(fields))
	for _, f := range fields {
		mine[f.name] = f
	}

	kindNames := map[kind]string{
		kindString: "string", kindInt: "int", kindFloat: "float", kindBool: "bool",
		kindOptInt: "optional[int]", kindOptString: "optional[string]",
		kindStringList: "list[string]",
	}

	for _, expected := range want.Fields {
		got, ok := mine[expected.Name]
		if !ok {
			t.Errorf("%s: missing from the Go table — the route would silently drop it",
				expected.Name)
			continue
		}
		delete(mine, expected.Name)

		if kindNames[got.kind] != expected.Type {
			t.Errorf("%s: type is %s, python declares %s",
				expected.Name, kindNames[got.kind], expected.Type)
		}
		if got.required != expected.Required {
			t.Errorf("%s: required is %v, python says %v",
				expected.Name, got.required, expected.Required)
		}
		if got.pattern != expected.Pattern {
			t.Errorf("%s: pattern is %q, python declares %q",
				expected.Name, got.pattern, expected.Pattern)
		}
		compareBound(t, expected.Name, "minimum", got.min, expected.GE)
		compareBound(t, expected.Name, "maximum", got.max, expected.LE)

		if !expected.Required && !sameDefault(got.def, expected.Default) {
			t.Errorf("%s: default is %#v, python's is %#v",
				expected.Name, got.def, expected.Default)
		}
	}
	for name := range mine {
		t.Errorf("%s: in the Go table but not in the model — it would be stored on jobs "+
			"the engine does not know how to read", name)
	}
}

func compareBound(t *testing.T, name, label string, got, want *float64) {
	t.Helper()
	switch {
	case got == nil && want == nil:
	case got == nil:
		t.Errorf("%s: no %s, python bounds it at %v — an unbounded value reaches the GPU",
			name, label, *want)
	case want == nil:
		t.Errorf("%s: %s of %v that python does not declare", name, label, *got)
	case math.Abs(*got-*want) > 1e-12:
		t.Errorf("%s: %s is %v, python's is %v", name, label, *got, *want)
	}
}

// JSON gives every number back as a float64, so a default of 8 arrives as 8.0.
func sameDefault(got, want any) bool {
	if number, ok := asNumber(got); ok {
		other, ok := asNumber(want)
		return ok && math.Abs(number-other) < 1e-12
	}
	if list, ok := got.([]string); ok {
		other, ok := want.([]any)
		if !ok || len(list) != len(other) {
			return false
		}
		for i, item := range list {
			if other[i] != item {
				return false
			}
		}
		return true
	}
	return reflect.DeepEqual(got, want)
}

// --- behaviour ------------------------------------------------------------

func minimalRequest() map[string]any {
	return map[string]any{"video_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}
}

func TestBuildFillsEveryDefault(t *testing.T) {
	config, err := Build(minimalRequest())
	if err != nil {
		t.Fatalf("build: %v", err)
	}
	// The engine reads jobs.config directly; a missing key is a KeyError deep
	// in a worker rather than a 400 here.
	for _, name := range FieldNames() {
		if _, ok := config.Values[name]; !ok {
			t.Errorf("%s is absent from the built config", name)
		}
	}
	if config.String("hide_mode") != "hide_video_1" {
		t.Errorf("hide_mode: %v", config.Values["hide_mode"])
	}
	if config.Values["metadata_clean"] != true {
		t.Errorf("metadata_clean should default to true, got %v", config.Values["metadata_clean"])
	}
}

func TestBuildRequiresVideoID(t *testing.T) {
	if _, err := Build(map[string]any{}); !errors.Is(err, ErrInvalid) {
		t.Errorf("got %v, want a validation error", err)
	}
}

// The bounds are cost controls: an unbounded step count or batch size is GPU
// time someone pays for.
func TestBuildEnforcesBounds(t *testing.T) {
	cases := map[string]any{
		"eps":             1.0,
		"batch_size":      0,
		"uap_epochs":      100,
		"uap_sample_size": 1000,
		"hv4_steps":       100000,
		"hv4_epsilon":     5.0,
		"lambda_yolo":     2.0,
		"lsb_affect_bits": 9,
		"audio_intensity": 0.0,
	}
	for name, value := range cases {
		t.Run(name, func(t *testing.T) {
			body := minimalRequest()
			body[name] = value
			if _, err := Build(body); !errors.Is(err, ErrInvalid) {
				t.Errorf("accepted %s=%v", name, value)
			}
		})
	}
}

func TestBuildEnforcesPatterns(t *testing.T) {
	cases := map[string]any{
		"hide_mode":       "hide_video_9",
		"execution_route": "sideways",
		"method":          "sgd",
		"quality":         "ultra",
		"face_mode":       "borrow",
		"hv4_model":       "large",
		"hv4_language":    "portuguese",
		"lsb_mode":        "hide",
		"metadata_mode":   "keep",
	}
	for name, value := range cases {
		t.Run(name, func(t *testing.T) {
			body := minimalRequest()
			body[name] = value
			if _, err := Build(body); !errors.Is(err, ErrInvalid) {
				t.Errorf("accepted %s=%v", name, value)
			}
		})
	}
}

// An ASR attack with nothing to aim at would fail deep in the pipeline, after
// the GPU had been paid for.
func TestHV4RequiresATargetText(t *testing.T) {
	body := minimalRequest()
	body["hide_mode"] = "hide_video_4"
	if _, err := Build(body); !errors.Is(err, ErrInvalid) {
		t.Error("accepted hide_video_4 with no target text")
	}
	body["hv4_target_text"] = "   "
	if _, err := Build(body); !errors.Is(err, ErrInvalid) {
		t.Error("accepted whitespace as a target text")
	}
	body["hv4_target_text"] = "olá mundo"
	if _, err := Build(body); err != nil {
		t.Errorf("rejected a valid hide_video_4 request: %v", err)
	}
	// The requirement is specific to that module.
	other := minimalRequest()
	other["hide_mode"] = "hide_video_1"
	if _, err := Build(other); err != nil {
		t.Errorf("hv4 target text was required for another module: %v", err)
	}
}

func TestAudioModeAcceptsAList(t *testing.T) {
	body := minimalRequest()
	body["audio_mode"] = "noise, jitter,psycho"
	if _, err := Build(body); err != nil {
		t.Errorf("rejected a valid audio mode list: %v", err)
	}
	body["audio_mode"] = "noise,teleport"
	if _, err := Build(body); !errors.Is(err, ErrInvalid) {
		t.Error("accepted an unknown audio mode")
	}
}

// pydantic ignores unknown keys, so a newer client must not have its job
// refused — but the config that reaches the engine carries only known
// parameters.
func TestUnknownFieldsAreIgnoredNotStored(t *testing.T) {
	body := minimalRequest()
	body["a_field_from_a_newer_client"] = "surprise"

	config, err := Build(body)
	if err != nil {
		t.Fatalf("build: %v", err)
	}
	if _, ok := config.Values["a_field_from_a_newer_client"]; ok {
		t.Error("an unknown field was stored on the job config")
	}
}

// An explicit null means "use the default", as it does in pydantic for an
// Optional field.
func TestNullMeansDefault(t *testing.T) {
	body := minimalRequest()
	body["yolo_target_class"] = nil
	body["clip_target_text"] = nil

	config, err := Build(body)
	if err != nil {
		t.Fatalf("build: %v", err)
	}
	if config.Values["yolo_target_class"] != nil {
		t.Errorf("yolo_target_class: %v", config.Values["yolo_target_class"])
	}
	if config.String("clip_target_text") != "an empty room" {
		t.Errorf("clip_target_text: %v", config.Values["clip_target_text"])
	}
}

// A step count given as 150.5 is a client bug; truncating it silently would
// hide that.
func TestIntegerFieldsRejectFractions(t *testing.T) {
	body := minimalRequest()
	body["hv4_steps"] = 150.5
	if _, err := Build(body); !errors.Is(err, ErrInvalid) {
		t.Error("accepted a fractional step count")
	}
}

func TestFloatFieldsRejectNaNAndInfinity(t *testing.T) {
	for name, value := range map[string]float64{
		"NaN": math.NaN(), "+Inf": math.Inf(1), "-Inf": math.Inf(-1),
	} {
		t.Run(name, func(t *testing.T) {
			body := minimalRequest()
			body["eps"] = value
			if _, err := Build(body); !errors.Is(err, ErrInvalid) {
				t.Errorf("accepted eps=%v", value)
			}
		})
	}
}

func TestWrongTypesAreRejected(t *testing.T) {
	cases := map[string]any{
		"hide_mode":       42,
		"eps":             "0.05",
		"metadata_clean":  "yes",
		"batch_size":      "8",
		"ensemble_models": "yolov8n",
		"uap_mode":        1,
	}
	for name, value := range cases {
		t.Run(name, func(t *testing.T) {
			body := minimalRequest()
			body[name] = value
			if _, err := Build(body); !errors.Is(err, ErrInvalid) {
				t.Errorf("accepted %s=%#v", name, value)
			}
		})
	}
}
