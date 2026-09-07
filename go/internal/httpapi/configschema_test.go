package httpapi

import (
	"encoding/json"
	"net/http"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/labels"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// modulesIn pulls the module ids out of a decoded document.
func modulesIn(t *testing.T, body map[string]any) []string {
	t.Helper()
	raw, ok := body["modules"].([]any)
	if !ok {
		t.Fatalf("no modules in %v", body)
	}
	ids := make([]string, 0, len(raw))
	for _, item := range raw {
		module, ok := item.(map[string]any)
		if !ok {
			t.Fatalf("module is not an object: %v", item)
		}
		id, _ := module["id"].(string)
		ids = append(ids, id)
	}
	return ids
}

// A form for a module the caller cannot run ends in a 403 from /api/process,
// so it is not offered at all.
func TestConfigSchemaIsLimitedToGrantedModules(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	user.AllowedModules = []string{"hide_video_2", "hide_image_1"}
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodGet, "/api/config-schema", nil,
		withCookie("adv_session", h.token(t, user, nil)))
	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}

	got := modulesIn(t, body)
	if len(got) != 2 || got[0] != "hide_video_2" || got[1] != "hide_image_1" {
		t.Errorf("modules: %v, want only the two granted ones", got)
	}
}

// An admin's grants are always complete, so the whole form is theirs.
func TestConfigSchemaGivesAnAdminEveryModule(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodGet, "/api/config-schema", nil,
		withCookie("adv_session", h.token(t, admin, nil)))
	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// Seven since HV5 landed. Asserted against the grant list rather than a
	// literal so a new module fails here once, loudly, rather than silently
	// never appearing in the form.
	if got := modulesIn(t, body); len(got) != len(users.AllModules) {
		t.Errorf("an admin got %d modules: %v", len(got), got)
	}
}

// The response is per-user twice over — by role and by grant — so anything in
// front of it holding a copy would serve one user's form to another.
func TestConfigSchemaIsNotCacheable(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	user.AllowedModules = []string{"hide_video_1"}
	h := newAuthHarness(t, user)

	res, _ := h.call(t, http.MethodGet, "/api/config-schema", nil,
		withCookie("adv_session", h.token(t, user, nil)))
	if got := res.Header.Get("Cache-Control"); got != "no-store" {
		t.Errorf("Cache-Control is %q", got)
	}
}

// The end-to-end version of what the configschema package tests in isolation:
// what actually crosses the wire to a regular user carries no real names in
// anything they are shown.
func TestConfigSchemaResponseHidesNamesFromARegularUser(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	user.AllowedModules = []string{"hide_video_1"}
	h := newAuthHarness(t, user)

	_, body := h.call(t, http.MethodGet, "/api/config-schema", nil,
		withCookie("adv_session", h.token(t, user, nil)))

	for _, shown := range displayedText(t, body) {
		if labels.MaskString(shown) != shown {
			t.Errorf("a regular user is shown %q", shown)
		}
	}
}

func TestConfigSchemaNeedsASession(t *testing.T) {
	h := newAuthHarness(t, testUser(t, regularID, "regular", users.RoleUser))

	res, _ := h.call(t, http.MethodGet, "/api/config-schema", nil)
	if res.StatusCode != http.StatusUnauthorized {
		t.Errorf("status: got %d, want 401", res.StatusCode)
	}
}

// displayedText walks the decoded document and returns the strings a person
// reads. Field names and choice values are the wire contract and are excluded;
// see configschema.TestWireIdentifiersAreNotHidden.
func displayedText(t *testing.T, body map[string]any) []string {
	t.Helper()
	encoded, err := json.Marshal(body)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var document struct {
		Modules []struct {
			Name    string `json:"name"`
			Summary string `json:"summary"`
			Groups  []struct {
				Title  string `json:"title"`
				Fields []struct {
					Label       string `json:"label"`
					Hint        string `json:"hint"`
					Placeholder string `json:"placeholder"`
					Choices     []struct {
						Label string `json:"label"`
					} `json:"choices"`
				} `json:"fields"`
			} `json:"groups"`
		} `json:"modules"`
	}
	if err := json.Unmarshal(encoded, &document); err != nil {
		t.Fatalf("decode: %v", err)
	}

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
