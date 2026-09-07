// Package configschema describes the processing form to a client.
//
// It exists because the form cannot be written into the SPA. Several of the
// controls are named after real models and techniques, and hiding those from a
// regular user is a product requirement that `labels.go` enforces on every
// response — a control worth nothing if the same names are sitting in the
// JavaScript bundle, which `webapp/scripts/check-bundle.mjs` refuses to ship.
// So the client is told what to render, and what it is told depends on who is
// asking.
//
// This is the replacement for backend/auth/page_filter.py, which did the same
// thing by cutting <!--ADMIN-ONLY--> regions out of index.html before serving
// it. The mechanism is different — data rather than markup surgery — but the
// rule is identical: the decision happens on the server, before serialisation,
// so the admin wording never reaches a non-admin client at all.
//
// The *values* are shared. Only wording differs by role: a regular user picks
// "Objetos" where an admin picks "YOLO", and both send `target_model=yolo`.
// That is the same split the old markup encoded as <!--A-->/<!--U--> pairs.
package configschema

import (
	"fmt"

	"github.com/DairoJunior/hidevideo/go/internal/jobconfig"
)

// Version identifies the shape of this document, not its content. A client
// that does not recognise it should refuse to render rather than guess.
const Version = "1"

// Control is how a field is presented. Deliberately a small closed set: a
// schema that can ask for any widget is a schema the client cannot render
// completely, and an unrecognised control would silently drop a parameter.
type Control string

const (
	ControlText     Control = "text"
	ControlChoice   Control = "choice"
	ControlToggle   Control = "toggle"
	ControlSlider   Control = "slider"
	ControlNumber   Control = "number"
	ControlUploadID Control = "upload_id"
)

// Choice is one option of a ControlChoice field.
type Choice struct {
	Value string `json:"value"`
	Label string `json:"label"`
}

// Condition hides a field until another one has a given value.
//
// The toggle-reveals-its-weights pattern the form uses throughout: switching
// on the hash attack is what makes its weight worth showing. Expressed here
// rather than in the client so the two cannot drift.
type Condition struct {
	Field  string `json:"field"`
	Equals any    `json:"equals"`
}

// Field is one control, already resolved for the role that asked.
type Field struct {
	Name    string  `json:"name"`
	Control Control `json:"control"`
	Label   string  `json:"label"`
	Hint    string  `json:"hint,omitempty"`

	// The value the server will use if the client sends nothing. Taken from
	// the jobconfig table rather than repeated here, so a default cannot be
	// shown as one thing and applied as another.
	Default any `json:"default"`

	// Bounds, for the numeric controls. Also from jobconfig, for the same
	// reason: these are the values the request is actually validated against.
	Min  *float64 `json:"min,omitempty"`
	Max  *float64 `json:"max,omitempty"`
	Step *float64 `json:"step,omitempty"`

	Choices  []Choice   `json:"choices,omitempty"`
	ShowWhen *Condition `json:"show_when,omitempty"`

	// Placeholder for the free-text fields, where an example is most of the
	// explanation.
	Placeholder string `json:"placeholder,omitempty"`
}

// Group is a titled run of fields. `Advanced` groups start collapsed: the form
// has fifty-odd parameters and almost nobody needs more than four of them.
type Group struct {
	ID       string  `json:"id"`
	Title    string  `json:"title"`
	Advanced bool    `json:"advanced,omitempty"`
	Fields   []Field `json:"fields"`
}

// Module is one product module's whole form.
type Module struct {
	ID      string  `json:"id"`
	Name    string  `json:"name"`
	Summary string  `json:"summary"`
	Groups  []Group `json:"groups"`
}

// Document is what the route returns.
type Document struct {
	Version string   `json:"version"`
	Modules []Module `json:"modules"`
}

// --- the authored table ---------------------------------------------------

// text is a string with a wording for each role.
//
// A struct rather than two parallel maps so a missing user wording is a
// compile-time hole rather than a silent leak of the admin one. `user` empty
// means the two are the same, which is the common case — most of this form is
// about intensity and speed, not about what is under it.
type text struct {
	admin string
	user  string
}

func (t text) forRole(isAdmin bool) string {
	if isAdmin || t.user == "" {
		return t.admin
	}
	return t.user
}

type choiceSpec struct {
	value string
	label text
}

type fieldSpec struct {
	name        string
	control     Control
	label       text
	hint        text
	placeholder string
	step        *float64
	choices     []choiceSpec
	showWhen    *Condition
}

type groupSpec struct {
	id       string
	title    text
	advanced bool
	fields   []fieldSpec
}

type moduleSpec struct {
	id      string
	name    text
	summary text
	groups  []groupSpec
}

func ptr(v float64) *float64 { return &v }

// Build resolves the table for one role.
//
// Bounds and defaults are read from jobconfig, so this cannot describe a field
// the request validator does not accept, and cannot advertise a range the
// validator would reject. A name that is not in that table is a programming
// error and panics at start-up rather than serving a form that cannot be
// submitted.
func Build(isAdmin bool) Document {
	document := Document{Version: Version, Modules: make([]Module, 0, len(modules))}

	for _, module := range modules {
		resolved := Module{
			ID:      module.id,
			Name:    module.name.forRole(isAdmin),
			Summary: module.summary.forRole(isAdmin),
			Groups:  make([]Group, 0, len(module.groups)),
		}

		for _, group := range module.groups {
			fields := make([]Field, 0, len(group.fields))
			for _, spec := range group.fields {
				fields = append(fields, spec.resolve(isAdmin))
			}
			resolved.Groups = append(resolved.Groups, Group{
				ID: group.id, Title: group.title.forRole(isAdmin),
				Advanced: group.advanced, Fields: fields,
			})
		}
		document.Modules = append(document.Modules, resolved)
	}
	return document
}

func (s fieldSpec) resolve(isAdmin bool) Field {
	bounds, ok := jobconfig.Describe(s.name)
	if !ok {
		// Unreachable in a build that passes its tests, which assert every
		// name here is in the jobconfig table. Panicking rather than omitting
		// the field: a form quietly missing a control is worse than a loud
		// failure at start-up.
		panic(fmt.Sprintf("configschema: %q is not a parameter the process route accepts", s.name))
	}

	field := Field{
		Name:        s.name,
		Control:     s.control,
		Label:       s.label.forRole(isAdmin),
		Hint:        s.hint.forRole(isAdmin),
		Default:     bounds.Default,
		Min:         bounds.Min,
		Max:         bounds.Max,
		Step:        s.step,
		Placeholder: s.placeholder,
		ShowWhen:    s.showWhen,
	}
	for _, choice := range s.choices {
		field.Choices = append(field.Choices, Choice{
			Value: choice.value, Label: choice.label.forRole(isAdmin),
		})
	}
	return field
}
