package httpapi

import (
	"context"
	"net/http"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/admin"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// --- a store that records what reached it ---------------------------------

type fakeAdminStore struct {
	queue     admin.QueueStatus
	models    admin.ModelStatus
	promoted  []promotion
	promoteAs error
}

type promotion struct{ releaseID, actorID, eventType string }

func (f *fakeAdminStore) QueueStatus(context.Context) (admin.QueueStatus, error) {
	return f.queue, nil
}

func (f *fakeAdminStore) ModelStatus(context.Context) (admin.ModelStatus, error) {
	return f.models, nil
}

func (f *fakeAdminStore) Promote(_ context.Context, releaseID, actorID, eventType string) error {
	if f.promoteAs != nil {
		return f.promoteAs
	}
	f.promoted = append(f.promoted, promotion{releaseID, actorID, eventType})
	return nil
}

const testRelease = "3f1d8c2e-9b47-4a5d-8e21-0c6b7a9d4f13"

// adminHarness builds a server whose admin surface is wired to a fake, plus the
// two accounts every check below needs.
func adminHarness(t *testing.T, extra ...users.User) (*harness, *fakeAdminStore, users.User, users.User) {
	t.Helper()
	admin2fa := testUser(t, adminID, "admin", users.RoleAdmin)
	admin2fa.TOTPEnabled = true
	regular := testUser(t, regularID, "regular", users.RoleUser)

	// Initialised the way the real store initialises them: the lists are
	// always present, never null, because a client maps over them directly.
	store := &fakeAdminStore{
		queue: admin.QueueStatus{
			Workers: []admin.LegacyWorker{}, Pools: []admin.PoolDepth{},
			Active: []admin.ActiveJob{},
		},
		models: admin.ModelStatus{
			Releases: []admin.Release{}, Workers: []admin.WorkerModel{},
			Events: []admin.ReleaseEvent{},
		},
	}
	h := newAuthHarness(t, append([]users.User{admin2fa, regular}, extra...)...)
	h.server.admin = store
	h.handler = h.server.Handler()
	return h, store, admin2fa, regular
}

// withOrigin makes a request look like it came from a page on this site, which
// is what the browser does and what the mutation guard requires.
func withOrigin(host string) func(*http.Request) {
	return func(r *http.Request) { r.Header.Set("Origin", "http://"+host) }
}

// --- the rule this whole surface rests on ---------------------------------

// A regular user must not reach any of it. Not "sees an empty page" — refused,
// by the API, on every route, whether or not the SPA offers a link.
func TestAdminRoutesRefuseARegularUser(t *testing.T) {
	h, _, _, regular := adminHarness(t)
	cookie := withCookie("adv_session", h.token(t, regular, nil))

	for _, route := range adminOnly {
		t.Run(route.method+" "+route.path, func(t *testing.T) {
			res, body := h.call(t, route.method, route.path,
				map[string]any{"release_id": testRelease, "confirmation": "PROMOVER"},
				cookie, withOrigin("example.com"))
			if res.StatusCode != http.StatusForbidden {
				t.Fatalf("status: got %d, want 403 (%v)", res.StatusCode, body)
			}
			if body["detail"] != "Admin privileges required" {
				t.Errorf("detail: %v", body["detail"])
			}
		})
	}
}

// And no session at all is a 401, not a 403: the difference tells a client
// whether to log in or to give up.
func TestAdminRoutesNeedASession(t *testing.T) {
	h, _, _, _ := adminHarness(t)

	for _, route := range adminOnly {
		res, _ := h.call(t, route.method, route.path, map[string]any{})
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s %s: got %d, want 401", route.method, route.path, res.StatusCode)
		}
	}
}

// The role is read from the account on every request, so removing someone's
// admin rights takes effect at once rather than when their session expires.
func TestDemotingAnAdminTakesEffectOnTheNextRequest(t *testing.T) {
	h, _, adminUser, _ := adminHarness(t)
	cookie := withCookie("adv_session", h.token(t, adminUser, nil))

	res, _ := h.call(t, http.MethodGet, "/api/admin/workers", nil, cookie)
	if res.StatusCode != http.StatusOK {
		t.Fatalf("an admin was refused: %d", res.StatusCode)
	}

	// Same token, same session — the account is what changed.
	demoted := adminUser
	demoted.Role = users.RoleUser
	h.users.byID[demoted.ID] = demoted

	res, body := h.call(t, http.MethodGet, "/api/admin/workers", nil, cookie)
	if res.StatusCode != http.StatusForbidden {
		t.Errorf("a demoted admin still got %d (%v)", res.StatusCode, body)
	}
}

// --- the extra guards on anything that changes state ----------------------

// Promoting a release changes what every worker runs. A session cookie alone
// must not be enough, so the acting admin needs a second factor enrolled.
func TestReleaseChangesRequireASecondFactor(t *testing.T) {
	noFactor := testUser(t, "5f5f5f5f-5f5f-4f5f-8f5f-5f5f5f5f5f5f", "admin-no-2fa", users.RoleAdmin)
	h, store, _, _ := adminHarness(t, noFactor)
	cookie := withCookie("adv_session", h.token(t, noFactor, nil))

	for _, route := range mutatingAdminOnly {
		res, body := h.call(t, route.method, route.path,
			map[string]any{"release_id": testRelease, "confirmation": "PROMOVER"},
			cookie, withOrigin("example.com"))
		if res.StatusCode != http.StatusForbidden {
			t.Errorf("%s: got %d, want 403 (%v)", route.path, res.StatusCode, body)
		}
		if body["detail"] != "Ative o 2FA antes de alterar modelos" {
			t.Errorf("%s: detail %v", route.path, body["detail"])
		}
	}
	if len(store.promoted) != 0 {
		t.Errorf("a release was changed without a second factor: %v", store.promoted)
	}
}

// A cross-site page must not be able to promote a release, even with a valid
// cookie. SameSite=Strict is the first line; this is the one that does not
// depend on the browser honouring it.
func TestReleaseChangesRequireASameOriginRequest(t *testing.T) {
	h, store, adminUser, _ := adminHarness(t)
	cookie := withCookie("adv_session", h.token(t, adminUser, nil))

	cases := map[string]func(*http.Request){
		"another site": func(r *http.Request) { r.Header.Set("Origin", "https://evil.example") },
		// A browser sends Origin on every POST, so its absence means the
		// request did not come from a page on this site.
		"no origin header": func(*http.Request) {},
	}

	for name, opt := range cases {
		t.Run(name, func(t *testing.T) {
			res, body := h.call(t, http.MethodPost, "/api/admin/models/promote",
				map[string]any{"release_id": testRelease, "confirmation": "PROMOVER"},
				cookie, opt)
			if res.StatusCode != http.StatusForbidden {
				t.Fatalf("status: got %d, want 403 (%v)", res.StatusCode, body)
			}
			if body["detail"] != "Origem inválida" {
				t.Errorf("detail: %v", body["detail"])
			}
		})
	}
	if len(store.promoted) != 0 {
		t.Errorf("a cross-origin request changed a release: %v", store.promoted)
	}
}

// The typed word is the last guard, and it is per-action: confirming a
// promotion must not carry a rollback through.
func TestReleaseChangesRequireTheRightWord(t *testing.T) {
	h, store, adminUser, _ := adminHarness(t)
	cookie := withCookie("adv_session", h.token(t, adminUser, nil))

	cases := []struct{ path, confirmation string }{
		{"/api/admin/models/promote", "REVERTER"},
		{"/api/admin/models/rollback", "PROMOVER"},
		{"/api/admin/models/promote", "promover"},
		{"/api/admin/models/promote", ""},
	}
	for _, tc := range cases {
		res, body := h.call(t, http.MethodPost, tc.path,
			map[string]any{"release_id": testRelease, "confirmation": tc.confirmation},
			cookie, withOrigin("example.com"))
		if res.StatusCode != http.StatusBadRequest {
			t.Errorf("%s with %q: got %d, want 400 (%v)",
				tc.path, tc.confirmation, res.StatusCode, body)
		}
	}
	if len(store.promoted) != 0 {
		t.Errorf("a wrong confirmation changed a release: %v", store.promoted)
	}
}

func TestMalformedReleaseIDIsRefused(t *testing.T) {
	h, store, adminUser, _ := adminHarness(t)
	cookie := withCookie("adv_session", h.token(t, adminUser, nil))

	for _, id := range []string{"", "not-a-uuid", "3f1d8c2e9b474a5d8e210c6b7a9d4f13", testRelease + "x"} {
		res, _ := h.call(t, http.MethodPost, "/api/admin/models/promote",
			map[string]any{"release_id": id, "confirmation": "PROMOVER"},
			cookie, withOrigin("example.com"))
		if res.StatusCode != http.StatusBadRequest {
			t.Errorf("release id %q: got %d, want 400", id, res.StatusCode)
		}
	}
	if len(store.promoted) != 0 {
		t.Errorf("a malformed id reached the store: %v", store.promoted)
	}
}

// --- what happens when every guard is satisfied ---------------------------

// The two actions are the same write and differ only in what is recorded, so
// the audit event type is the thing worth asserting.
func TestPromoteAndRollbackRecordDifferentEvents(t *testing.T) {
	h, store, adminUser, _ := adminHarness(t)
	cookie := withCookie("adv_session", h.token(t, adminUser, nil))

	for _, tc := range []struct{ path, confirmation, event string }{
		{"/api/admin/models/promote", "PROMOVER", "release_promoted"},
		{"/api/admin/models/rollback", "REVERTER", "release_rollback"},
	} {
		res, body := h.call(t, http.MethodPost, tc.path,
			map[string]any{"release_id": testRelease, "confirmation": tc.confirmation},
			cookie, withOrigin("example.com"))
		if res.StatusCode != http.StatusOK {
			t.Fatalf("%s: got %d (%v)", tc.path, res.StatusCode, body)
		}
	}

	if len(store.promoted) != 2 {
		t.Fatalf("recorded %d changes, want 2", len(store.promoted))
	}
	if store.promoted[0].eventType != "release_promoted" ||
		store.promoted[1].eventType != "release_rollback" {
		t.Errorf("event types: %v", store.promoted)
	}
	// Attribution is the point of the audit row.
	for _, change := range store.promoted {
		if change.actorID != adminUser.ID {
			t.Errorf("actor recorded as %q, want the acting admin", change.actorID)
		}
		if change.releaseID != testRelease {
			t.Errorf("release recorded as %q", change.releaseID)
		}
	}
}

func TestAdminReadsReachTheStore(t *testing.T) {
	h, store, adminUser, _ := adminHarness(t)
	store.queue.PendingJobs = 3
	store.queue.QueuedJobs = 1
	cookie := withCookie("adv_session", h.token(t, adminUser, nil))

	res, body := h.call(t, http.MethodGet, "/api/admin/workers", nil, cookie)
	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: %d (%v)", res.StatusCode, body)
	}
	// The keys the legacy admin page reads, which must survive the cutover.
	if body["pending_jobs"] != 3.0 {
		t.Errorf("pending_jobs: %v", body["pending_jobs"])
	}
	if _, ok := body["workers"].([]any); !ok {
		t.Errorf("workers should be a list, got %v", body["workers"])
	}
	if body["queued_jobs"] != 1.0 {
		t.Errorf("queued_jobs: %v", body["queued_jobs"])
	}

	res, body = h.call(t, http.MethodGet, "/api/admin/models", nil, cookie)
	if res.StatusCode != http.StatusOK {
		t.Fatalf("models status: %d (%v)", res.StatusCode, body)
	}
	for _, key := range []string{"releases", "workers", "events"} {
		if _, ok := body[key].([]any); !ok {
			t.Errorf("%s should be a list, got %v", key, body[key])
		}
	}
}

// Without a store the routes must not exist. A registered route backed by
// nothing would answer 500 to an admin and look like an outage.
func TestAdminRoutesAreAbsentWithoutAStore(t *testing.T) {
	adminUser := testUser(t, adminID, "admin", users.RoleAdmin)
	adminUser.TOTPEnabled = true
	h := newAuthHarness(t, adminUser)

	res, _ := h.call(t, http.MethodGet, "/api/admin/workers", nil,
		withCookie("adv_session", h.token(t, adminUser, nil)))
	if res.StatusCode != http.StatusNotFound {
		t.Errorf("status: got %d, want 404", res.StatusCode)
	}
}

func TestIsUUID(t *testing.T) {
	valid := []string{testRelease, "00000000-0000-0000-0000-000000000000",
		"3F1D8C2E-9B47-4A5D-8E21-0C6B7A9D4F13"}
	for _, value := range valid {
		if !isUUID(value) {
			t.Errorf("rejected %q", value)
		}
	}
	invalid := []string{"", "x", testRelease + "0", "3f1d8c2e_9b47-4a5d-8e21-0c6b7a9d4f13",
		"3f1d8c2e-9b47-4a5d-8e21-0c6b7a9d4g13"}
	for _, value := range invalid {
		if isUUID(value) {
			t.Errorf("accepted %q", value)
		}
	}
}
