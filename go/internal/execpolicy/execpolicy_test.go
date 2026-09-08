package execpolicy

import (
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"testing"
)

type vectors struct {
	PolicyVersion int            `json:"policy_version"`
	WebReport     map[string]any `json:"web_report"`
	Cases         []struct {
		ModuleID       string   `json:"module_id"`
		RequestedRoute string   `json:"requested_route"`
		Decision       Decision `json:"decision"`
	} `json:"cases"`
}

// The reasons are user-facing Portuguese shown next to a routing choice, and
// they are assembled by a policy that weighs six thresholds. Rewriting that
// wording by hand is exactly how it drifts, so it is pinned against what
// Python actually returns for every module and route.
func TestResolveMatchesPython(t *testing.T) {
	raw, err := os.ReadFile("testdata/vectors.json")
	if err != nil {
		t.Fatalf("read vectors: %v", err)
	}
	var v vectors
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatalf("parse vectors: %v", err)
	}
	if len(v.Cases) == 0 {
		t.Fatal("fixture carries no cases")
	}
	if v.PolicyVersion != PolicyVersion {
		t.Fatalf("policy version: go has %d, python has %d", PolicyVersion, v.PolicyVersion)
	}
	// The whole simplification rests on the report being the empty web one.
	if v.WebReport["client_type"] != "web" {
		t.Fatalf("the fixture was not generated against the web report: %v", v.WebReport)
	}

	for _, tc := range v.Cases {
		t.Run(tc.ModuleID+"/"+tc.RequestedRoute, func(t *testing.T) {
			got, err := Resolve(tc.ModuleID, tc.RequestedRoute)
			if err != nil {
				t.Fatalf("resolve: %v", err)
			}
			if !reflect.DeepEqual(got, tc.Decision) {
				t.Errorf("decision differs\n go     %+v\n python %+v", got, tc.Decision)
			}
		})
	}
}

func TestResolveRejectsUnknownInput(t *testing.T) {
	if _, err := Resolve("hide_video_9", "auto"); !errors.Is(err, ErrUnknownModule) {
		t.Errorf("unknown module: %v", err)
	}
	if _, err := Resolve("hide_video_1", "sideways"); !errors.Is(err, ErrUnknownRoute) {
		t.Errorf("unknown route: %v", err)
	}
}

// Every module the product offers has to route, or a user is handed a 500 for
// a module the UI showed them.
func TestEveryModuleRoutes(t *testing.T) {
	for _, module := range []string{
		"hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
		"hide_image_1", "hide_image_2",
	} {
		if !KnownModule(module) {
			t.Errorf("%s has no routing profile", module)
		}
	}
}
