// Package jobconfig validates a processing request and turns it into the
// config a worker runs from.
//
// A port of ProcessRequest in backend/api/routes_process.py. The route accepts
// about sixty tuned parameters and stores them verbatim in jobs.config, which
// the engine reads; nothing here interprets them beyond checking they are in
// range. That checking is the point: several bounds decide how long a job
// occupies a GPU billed by the second, and a few decide whether the output is
// usable at all, so an unbounded value is a cost incident rather than a bad
// picture.
//
// The output is a map rather than a struct because that is what the schema
// stores and what the engine expects — request.model_dump() with every default
// filled in.
package jobconfig

import (
	"errors"
	"fmt"
	"math"
	"regexp"
	"sort"
	"strings"
)

type kind int

const (
	kindString kind = iota
	kindInt
	kindFloat
	kindBool
	kindOptInt
	kindOptString
	kindStringList
)

type field struct {
	name     string
	kind     kind
	required bool
	def      any
	pattern  string
	min, max *float64
}

func ptr(value float64) *float64 { return &value }

// compiled patterns, built once. A bad pattern here is a programming error, so
// it panics at init rather than failing the first request that hits it.
var patterns = func() map[string]*regexp.Regexp {
	out := make(map[string]*regexp.Regexp)
	for _, f := range fields {
		if f.pattern != "" {
			out[f.name] = regexp.MustCompile(f.pattern)
		}
	}
	return out
}()

// audioModes mirrors the set validate_audio_mode accepts. The value is a
// comma-separated list, so each element is checked.
var audioModes = map[string]bool{
	"noise": true, "jitter": true, "combined": true, "psycho": true,
	"pitch": true, "formant": true, "notch": true, "room": true, "all": true,
}

// ValidationError names the field that failed, so a client can point at it.
// Message is user-facing.
type ValidationError struct {
	Field   string
	Message string
}

func (e *ValidationError) Error() string {
	if e.Field == "" {
		return e.Message
	}
	return e.Field + ": " + e.Message
}

// ErrInvalid matches any validation failure.
var ErrInvalid = errors.New("jobconfig: invalid request")

func (e *ValidationError) Is(target error) bool { return target == ErrInvalid }

func invalid(name, format string, args ...any) error {
	return &ValidationError{Field: name, Message: fmt.Sprintf(format, args...)}
}

// Config is the validated request, ready to store on the job.
type Config struct {
	// Values is what goes into jobs.config: every field, defaults filled.
	Values map[string]any
}

// String reads a field the route itself needs. Panics on a field that is not a
// string in the table, which would be a programming error.
func (c Config) String(name string) string {
	value, _ := c.Values[name].(string)
	return value
}

// OptString returns a nullable string field and whether it was set.
func (c Config) OptString(name string) (string, bool) {
	value, ok := c.Values[name].(string)
	return value, ok && value != ""
}

// Build validates a decoded request body and fills in every default.
//
// Unknown keys are ignored rather than rejected: pydantic's default is to
// ignore extras, so a newer client sending a field this build does not know
// must not have its job refused. They are dropped rather than stored, which is
// also pydantic's behaviour — the config only ever contains known parameters.
func Build(raw map[string]any) (Config, error) {
	values := make(map[string]any, len(fields))

	for _, f := range fields {
		provided, present := raw[f.name]
		if !present || provided == nil {
			if f.required {
				return Config{}, invalid(f.name, "field required")
			}
			// A nullable field explicitly set to null is the same as absent,
			// and both mean the default.
			values[f.name] = f.def
			continue
		}
		value, err := coerce(f, provided)
		if err != nil {
			return Config{}, err
		}
		values[f.name] = value
	}

	if err := validateCrossFields(values); err != nil {
		return Config{}, err
	}
	return Config{Values: values}, nil
}

func coerce(f field, provided any) (any, error) {
	switch f.kind {
	case kindString, kindOptString:
		text, ok := provided.(string)
		if !ok {
			return nil, invalid(f.name, "expected a string")
		}
		if pattern, has := patterns[f.name]; has && !pattern.MatchString(text) {
			return nil, invalid(f.name, "does not match %s", f.pattern)
		}
		return text, nil

	case kindBool:
		value, ok := provided.(bool)
		if !ok {
			return nil, invalid(f.name, "expected a boolean")
		}
		return value, nil

	case kindInt, kindOptInt:
		number, ok := asNumber(provided)
		if !ok {
			return nil, invalid(f.name, "expected a number")
		}
		if number != math.Trunc(number) {
			// pydantic refuses a float where an int is declared rather than
			// truncating, and truncating a step count silently would be worse.
			return nil, invalid(f.name, "expected a whole number")
		}
		if err := checkBounds(f, number); err != nil {
			return nil, err
		}
		return int64(number), nil

	case kindFloat:
		number, ok := asNumber(provided)
		if !ok {
			return nil, invalid(f.name, "expected a number")
		}
		if math.IsNaN(number) || math.IsInf(number, 0) {
			return nil, invalid(f.name, "expected a finite number")
		}
		if err := checkBounds(f, number); err != nil {
			return nil, err
		}
		return number, nil

	case kindStringList:
		items, ok := provided.([]any)
		if !ok {
			return nil, invalid(f.name, "expected a list of strings")
		}
		out := make([]string, 0, len(items))
		for _, item := range items {
			text, ok := item.(string)
			if !ok {
				return nil, invalid(f.name, "expected a list of strings")
			}
			out = append(out, text)
		}
		return out, nil
	}
	return nil, invalid(f.name, "unsupported field")
}

func checkBounds(f field, number float64) error {
	if f.min != nil && number < *f.min {
		return invalid(f.name, "must be greater than or equal to %v", *f.min)
	}
	if f.max != nil && number > *f.max {
		return invalid(f.name, "must be less than or equal to %v", *f.max)
	}
	return nil
}

// asNumber accepts what encoding/json produces for a number, plus the integer
// types a caller might pass directly.
func asNumber(value any) (float64, bool) {
	switch typed := value.(type) {
	case float64:
		return typed, true
	case float32:
		return float64(typed), true
	case int:
		return float64(typed), true
	case int64:
		return float64(typed), true
	}
	return 0, false
}

// validateCrossFields ports the two @field_validator hooks, which depend on
// more than the field they sit on.
func validateCrossFields(values map[string]any) error {
	// An ASR attack with no target text has nothing to aim at, and the failure
	// would otherwise surface deep in the pipeline after the GPU was paid for.
	if values["hide_mode"] == "hide_video_4" {
		target, _ := values["hv4_target_text"].(string)
		if strings.TrimSpace(target) == "" {
			return invalid("hv4_target_text", "hv4_target_text is required for hide_video_4")
		}
	}

	mode, _ := values["audio_mode"].(string)
	for _, item := range strings.Split(mode, ",") {
		item = strings.TrimSpace(item)
		if !audioModes[item] {
			return invalid("audio_mode", "Invalid audio mode: %s", item)
		}
	}
	return nil
}

// FieldNames lists the parameters the config carries, sorted. Exported for the
// contract test and for anything that needs to reason about the surface.
func FieldNames() []string {
	names := make([]string, 0, len(fields))
	for _, f := range fields {
		names = append(names, f.name)
	}
	sort.Strings(names)
	return names
}

// Bounds is what a client needs to render a control for a parameter: the value
// the server will apply if none is sent, and the range it will accept.
type Bounds struct {
	Default  any
	Min, Max *float64
}

// Describe reports the contract for one parameter.
//
// Exported so the config schema is built from this table rather than a second
// copy of it. A default shown to a user and a default applied to a job that
// disagree is the kind of thing nobody notices until a result is wrong.
func Describe(name string) (Bounds, bool) {
	for _, f := range fields {
		if f.name == name {
			return Bounds{Default: f.def, Min: f.min, Max: f.max}, true
		}
	}
	return Bounds{}, false
}
