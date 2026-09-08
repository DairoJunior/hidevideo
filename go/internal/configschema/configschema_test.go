package configschema

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/jobconfig"
	"github.com/DairoJunior/hidevideo/go/internal/labels"
)

// The modules the product offers, in the order the plan lists them.
var expectedModules = []string{
	"hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
	"hide_video_5", "hide_image_1", "hide_image_2",
}

func TestEveryModuleHasAForm(t *testing.T) {
	document := Build(true)
	if len(document.Modules) != len(expectedModules) {
		t.Fatalf("got %d modules, want %d", len(document.Modules), len(expectedModules))
	}
	for i, want := range expectedModules {
		module := document.Modules[i]
		if module.ID != want {
			t.Errorf("module %d is %q, want %q", i, module.ID, want)
		}
		if len(module.Groups) == 0 {
			t.Errorf("%s has no groups", module.ID)
		}
		for _, group := range module.Groups {
			if len(group.Fields) == 0 {
				t.Errorf("%s/%s has no fields", module.ID, group.ID)
			}
		}
	}
}

// The whole point of building the schema from jobconfig: a form that offers a
// control the route rejects, or a default the route would not apply, wastes a
// user's time and produces a job configured differently from what they saw.
func TestEveryFieldIsAcceptedByTheProcessRoute(t *testing.T) {
	for _, module := range Build(true).Modules {
		for _, group := range module.Groups {
			for _, field := range group.Fields {
				bounds, ok := jobconfig.Describe(field.Name)
				if !ok {
					t.Errorf("%s/%s: %q is not a process parameter",
						module.ID, group.ID, field.Name)
					continue
				}
				if !equalJSON(t, field.Default, bounds.Default) {
					t.Errorf("%s: default is %v, but the route applies %v",
						field.Name, field.Default, bounds.Default)
				}
			}
		}
	}
}

// A condition naming a field that is not in the same module can never become
// true, so the field it guards is unreachable — a control that silently never
// appears.
func TestConditionsReferenceFieldsInTheSameModule(t *testing.T) {
	for _, module := range Build(true).Modules {
		present := map[string]bool{}
		for _, group := range module.Groups {
			for _, field := range group.Fields {
				present[field.Name] = true
			}
		}
		for _, group := range module.Groups {
			for _, field := range group.Fields {
				if field.ShowWhen == nil {
					continue
				}
				if !present[field.ShowWhen.Field] {
					t.Errorf("%s: %q is shown when %q is set, but %q is not in this module",
						module.ID, field.Name, field.ShowWhen.Field, field.ShowWhen.Field)
				}
			}
		}
	}
}

// Every choice has to be one the validator's pattern accepts, or picking it
// produces a 422 the user cannot act on. Checked by actually building a config
// with that value, which is the same code path the route takes.
func TestEveryChoiceIsAcceptedByTheValidator(t *testing.T) {
	for _, module := range Build(true).Modules {
		for _, group := range module.Groups {
			for _, field := range group.Fields {
				for _, choice := range field.Choices {
					body := baseRequest(module.ID)
					body[field.Name] = choice.Value
					if _, err := jobconfig.Build(body); err != nil {
						t.Errorf("%s/%s=%q is offered but rejected: %v",
							module.ID, field.Name, choice.Value, err)
					}
				}
			}
		}
	}
}

// A slider or a number control with no range asks the client to invent one.
func TestNumericControlsCarryTheirBounds(t *testing.T) {
	for _, module := range Build(true).Modules {
		for _, group := range module.Groups {
			for _, field := range group.Fields {
				if field.Control != ControlSlider && field.Control != ControlNumber {
					continue
				}
				if field.Min == nil || field.Max == nil {
					t.Errorf("%s/%s: %s has no bounds", module.ID, group.ID, field.Name)
				}
				if field.Step == nil {
					t.Errorf("%s/%s: %s has no step", module.ID, group.ID, field.Name)
				}
			}
		}
	}
}

// A hint that says a field may be left empty, on a route that refuses an empty
// one, is not a small wording problem: it is an instruction to do the thing
// that will be rejected. `hv4_target_text` carried exactly that in both role
// wordings, and nothing here looked at hints, so the contradiction survived a
// suite that already knew the field was conditionally required — `baseRequest`
// works around it three lines from this test.
//
// Found by submitting the form's own defaults against a running stack, which is
// what `scripts/local_acceptance.py` now does on every module.
func TestNoHintInvitesAnEmptyValueTheRouteRefuses(t *testing.T) {
	for _, isAdmin := range []bool{true, false} {
		for _, module := range Build(isAdmin).Modules {
			for _, group := range module.Groups {
				for _, field := range group.Fields {
					if field.Control != ControlText {
						continue
					}
					if !strings.Contains(strings.ToLower(field.Hint), "vazio") {
						continue
					}
					body := baseRequest(module.ID)
					body[field.Name] = ""
					if _, err := jobconfig.Build(body); err != nil {
						t.Errorf("%s/%s: the hint offers an empty value (%q) that the route refuses: %v",
							module.ID, field.Name, field.Hint, err)
					}
				}
			}
		}
	}
}

// The reason this endpoint exists.
//
// The form is described by the server precisely so a regular user's client
// never receives the real wording — the same rule labels.go enforces on every
// other response, and the reason webapp/scripts/check-bundle.mjs can refuse a
// bundle containing these names: the SPA learns them at runtime or not at all.
//
// This checks the *display* strings. Wire identifiers are excluded and that is
// a deliberate, documented limit — see TestWireIdentifiersAreNotHidden.
func TestNonAdminWordingCarriesNoRealNames(t *testing.T) {
	for _, shown := range displayStrings(Build(false)) {
		if masked := labels.MaskString(shown); masked != shown {
			t.Errorf("non-admin wording contains a masked name: %q", shown)
		}
	}
}

// The counterpart: an admin is supposed to see the real thing, so a table where
// every wording had been genericised would pass the test above and be useless.
func TestAdminWordingKeepsTheRealNames(t *testing.T) {
	for _, shown := range displayStrings(Build(true)) {
		if labels.MaskString(shown) != shown {
			return
		}
	}
	t.Error("the admin schema has no real names in it, so both roles see the same form")
}

// Recorded rather than asserted away: the parameter names and their accepted
// values *are* real names — `target_model`, the value `yolo`, `method=pgd` —
// and a non-admin client receives them, because they are the wire contract and
// that client has to send them back.
//
// This is not a regression. The old UI shipped exactly the same strings to
// every role: page_filter.py swapped the visible text of a button and left
// `data-field="target_model" data-value="yolo"` in place beside it. Closing it
// would mean opaque aliases translated server-side, which is a protocol change
// and would break parity with the legacy client while both are live.
//
// The test exists so the gap is visible in the suite rather than implied by
// the absence of a test.
func TestWireIdentifiersAreNotHidden(t *testing.T) {
	var found bool
	for _, module := range Build(false).Modules {
		for _, group := range module.Groups {
			for _, field := range group.Fields {
				if labels.MaskString(field.Name) != field.Name {
					found = true
				}
				for _, choice := range field.Choices {
					if labels.MaskString(choice.Value) != choice.Value {
						found = true
					}
				}
			}
		}
	}
	if !found {
		t.Error("no wire identifier is a masked name any more — " +
			"if that is now true by design, delete this test and say so")
	}
}

// Wording that differs by role has to differ everywhere it is read, and the
// resolver is the one place that decides. A `user` left empty means "same for
// both", which is correct for most of this form and wrong for anything naming
// a model — hence the test above, which catches the mistake from the other end.
func TestRoleWordingResolves(t *testing.T) {
	both := text{admin: "Intensidade"}
	if got := both.forRole(false); got != "Intensidade" {
		t.Errorf("shared wording resolved to %q", got)
	}
	split := text{admin: "YOLO", user: "Objetos"}
	if got := split.forRole(true); got != "YOLO" {
		t.Errorf("admin got %q", got)
	}
	if got := split.forRole(false); got != "Objetos" {
		t.Errorf("user got %q", got)
	}
}

// JSON round-trips numbers as float64, and the schema's defaults come straight
// out of the jobconfig table as int/float/string/bool. Comparing through JSON
// is what the client will actually see.
func equalJSON(t *testing.T, a, b any) bool {
	t.Helper()
	left, err := json.Marshal(a)
	if err != nil {
		return false
	}
	right, err := json.Marshal(b)
	if err != nil {
		return false
	}
	return string(left) == string(right)
}

// baseRequest is the smallest config the validator accepts for a module, so a
// per-field check fails on the field under test rather than on a requirement
// that has nothing to do with it.
func baseRequest(module string) map[string]any {
	body := map[string]any{
		"video_id":  "00000000-0000-0000-0000-000000000000",
		"hide_mode": module,
	}
	if module == "hide_video_4" {
		// The only conditionally-required parameter: an ASR attack with no
		// target has nothing to aim at.
		body["hv4_target_text"] = "silêncio"
	}
	return body
}

// displayStrings is every string the schema puts in front of a person. Wire
// identifiers — field names and choice values — are deliberately not included.
func displayStrings(document Document) []string {
	var shown []string
	for _, module := range document.Modules {
		shown = append(shown, module.Name, module.Summary)
		for _, group := range module.Groups {
			shown = append(shown, group.Title)
			for _, field := range group.Fields {
				shown = append(shown, field.Label, field.Hint, field.Placeholder)
				for _, choice := range field.Choices {
					shown = append(shown, choice.Label)
				}
			}
		}
	}
	return shown
}
