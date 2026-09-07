package httpapi

import (
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// The web report is a constant here, so something has to hold it to what
// Python actually emits — the policy weighs every field of it, and a wrong
// zero would change which modules look runnable.
func TestWebCapabilityReportMatchesPython(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "execpolicy", "testdata", "vectors.json"))
	if err != nil {
		t.Skipf("execpolicy vectors not present: %v", err)
	}
	var fixture struct {
		WebReport map[string]any `json:"web_report"`
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatalf("parse vectors: %v", err)
	}
	if len(fixture.WebReport) == 0 {
		t.Fatal("the fixture carries no web report")
	}

	// Compare through JSON on both sides, so the comparison is of what a
	// client receives rather than of Go and Python literal types.
	encoded, err := json.Marshal(webCapabilityReport)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var mine map[string]any
	if err := json.Unmarshal(encoded, &mine); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}

	if !reflect.DeepEqual(mine, fixture.WebReport) {
		t.Errorf("the web capability report differs\n go     %v\n python %v",
			mine, fixture.WebReport)
	}
}

func TestCapabilitiesRoute(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodGet, "/api/runtime/capabilities", nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// This process is a server, never a desktop runtime — so it always
	// declares nothing, and every module's local profile fails against it.
	if body["client_type"] != "web" {
		t.Errorf("client_type: %v", body["client_type"])
	}
	// Empty lists, not null: the policy does set arithmetic on them.
	for _, key := range []string{"encoders", "models"} {
		if value, ok := body[key].([]any); !ok || len(value) != 0 {
			t.Errorf("%s should be an empty list, got %v", key, body[key])
		}
	}
}

func TestRecommendRoute(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/runtime/recommend",
		map[string]any{"module_id": "hide_video_1", "requested_route": "auto"},
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// The fields frontend/js/execution-routing.js reads.
	if body["selected_route"] != "cloud" || body["local_supported"] != false {
		t.Errorf("decision: %v", body)
	}
	if reasons, _ := body["reasons"].([]any); len(reasons) == 0 {
		t.Error("a decision should come with its reasons")
	}
	if body["policy_version"] != 1.0 {
		t.Errorf("policy_version: %v", body["policy_version"])
	}
}

// An omitted route means auto, as the pydantic model has it.
func TestRecommendDefaultsToAuto(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)

	_, body := h.call(t, http.MethodPost, "/api/runtime/recommend",
		map[string]any{"module_id": "hide_image_1"},
		withCookie("adv_session", h.token(t, user, nil)))

	if body["requested_route"] != "auto" {
		t.Errorf("requested_route: %v", body["requested_route"])
	}
}

// Insisting on local from a browser is a refusal, and the client reads
// detail.message out of the body.
func TestRecommendRefusesLocal(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/runtime/recommend",
		map[string]any{"module_id": "hide_video_1", "requested_route": "local"},
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusConflict {
		t.Fatalf("status: got %d, want 409 (%v)", res.StatusCode, body)
	}
	detail, ok := body["detail"].(map[string]any)
	if !ok {
		t.Fatalf("detail should be an object the routing client can read: %v", body["detail"])
	}
	if detail["message"] == nil {
		t.Errorf("detail: %v", detail)
	}
	// The decision travels with it, so the client can disable the local card.
	decision, _ := detail["decision"].(map[string]any)
	if decision["local_supported"] != false {
		t.Errorf("decision: %v", detail["decision"])
	}
}

func TestRecommendValidation(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	cases := map[string]map[string]any{
		"missing module": {"requested_route": "auto"},
		"unknown module": {"module_id": "hide_video_9"},
		"unknown route":  {"module_id": "hide_video_1", "requested_route": "sideways"},
		"empty route":    {"module_id": "hide_video_1", "requested_route": ""},
	}

	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			h := newAuthHarness(t, user)
			res, decoded := h.call(t, http.MethodPost, "/api/runtime/recommend", body,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusUnprocessableEntity {
				t.Errorf("status: got %d, want 422 (%v)", res.StatusCode, decoded)
			}
		})
	}
}

// The Python router mounts these behind get_current_user, so an anonymous
// caller must not learn what the install can run.
func TestRuntimeRoutesRequireAuthentication(t *testing.T) {
	h := newAuthHarness(t)

	for _, tc := range []struct{ method, path string }{
		{http.MethodGet, "/api/runtime/capabilities"},
		{http.MethodPost, "/api/runtime/recommend"},
	} {
		res, body := h.call(t, tc.method, tc.path, map[string]any{"module_id": "hide_video_1"})
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s %s: got %d, want 401 (%v)", tc.method, tc.path, res.StatusCode, body)
		}
	}
}
