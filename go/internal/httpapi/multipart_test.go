package httpapi

import (
	"context"
	"errors"
	"net/http"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/multipart"
	"github.com/DairoJunior/hidevideo/go/internal/objectstore"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

type fakeMultipart struct {
	view      multipart.View
	signed    []multipart.SignedPart
	completed uploads.Record
	parts     []objectstore.Part
	err       error
	lastCall  string
	lastUser  string
}

func (f *fakeMultipart) Start(_ context.Context, ownerID, _ string, _ int64, _, _, _ string) (multipart.View, error) {
	f.lastCall, f.lastUser = "start", ownerID
	return f.view, f.err
}

func (f *fakeMultipart) Status(_ context.Context, _, ownerID string) (multipart.View, error) {
	f.lastCall, f.lastUser = "status", ownerID
	return f.view, f.err
}

func (f *fakeMultipart) SignParts(_ context.Context, _, ownerID string, _ []int) ([]multipart.SignedPart, error) {
	f.lastCall, f.lastUser = "sign", ownerID
	return f.signed, f.err
}

func (f *fakeMultipart) Complete(_ context.Context, _, ownerID string, parts []objectstore.Part) (uploads.Record, error) {
	f.lastCall, f.lastUser, f.parts = "complete", ownerID, parts
	return f.completed, f.err
}

func (f *fakeMultipart) Abort(_ context.Context, _, ownerID string) (bool, error) {
	f.lastCall, f.lastUser = "abort", ownerID
	return f.err == nil, f.err
}

func withMultipart(t *testing.T, h *harness, service MultipartService) {
	t.Helper()
	h.server.multipart = service
	h.handler = h.server.Handler()
}

const testUploadID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"

func TestMultipartStart(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)
	service := &fakeMultipart{view: multipart.View{
		UploadID: testUploadID, PartSize: 16 << 20, ExpectedParts: 3,
		State:          uploads.StateUploading,
		CompletedParts: []objectstore.Part{{PartNumber: 1, ETag: "aaa", Size: 16 << 20}},
	}}
	withMultipart(t, h, service)

	res, body := h.call(t, http.MethodPost, "/api/multipart/start", map[string]any{
		"filename": "clip.mp4", "size": 40 << 20, "media_type": "video/mp4",
		"kind": "video", "idempotency_key": "idem-key-12345678",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// The keys frontend/js/multipart-upload.js reads.
	for _, key := range []string{"upload_id", "part_size", "expected_parts", "completed_parts", "state"} {
		if _, ok := body[key]; !ok {
			t.Errorf("response is missing %q: %v", key, body)
		}
	}
	parts, _ := body["completed_parts"].([]any)
	if len(parts) != 1 {
		t.Fatalf("completed_parts: %v", body["completed_parts"])
	}
	part, _ := parts[0].(map[string]any)
	if part["part_number"] != 1.0 || part["etag"] != "aaa" {
		t.Errorf("completed part: %v", part)
	}
	// The owner comes from the session, never from the request body — a client
	// must not be able to upload into someone else's prefix.
	if service.lastUser != regularID {
		t.Errorf("owner: got %q, want the session's user", service.lastUser)
	}
}

func TestMultipartRoutesRequireAuthentication(t *testing.T) {
	h := newAuthHarness(t)
	withMultipart(t, h, &fakeMultipart{})

	for _, tc := range []struct{ method, path string }{
		{http.MethodPost, "/api/multipart/start"},
		{http.MethodGet, "/api/multipart/" + testUploadID},
		{http.MethodPost, "/api/multipart/" + testUploadID + "/parts/sign"},
		{http.MethodDelete, "/api/multipart/" + testUploadID},
	} {
		res, body := h.call(t, tc.method, tc.path, map[string]any{})
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s %s: got %d, want 401 (%v)", tc.method, tc.path, res.StatusCode, body)
		}
	}
}

func TestMultipartStartValidation(t *testing.T) {
	cases := map[string]map[string]any{
		"missing filename": {"size": 1, "kind": "video", "idempotency_key": "idem-key-12345678"},
		"zero size":        {"filename": "a.mp4", "size": 0, "kind": "video", "idempotency_key": "idem-key-12345678"},
		"negative size":    {"filename": "a.mp4", "size": -1, "kind": "video", "idempotency_key": "idem-key-12345678"},
		"unknown kind":     {"filename": "a.mp4", "size": 1, "kind": "audio", "idempotency_key": "idem-key-12345678"},
	}
	user := testUser(t, regularID, "regular", users.RoleUser)

	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			h := newAuthHarness(t, user)
			service := &fakeMultipart{}
			withMultipart(t, h, service)

			res, decoded := h.call(t, http.MethodPost, "/api/multipart/start", body,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusUnprocessableEntity {
				t.Fatalf("status: got %d, want 422 (%v)", res.StatusCode, decoded)
			}
			if service.lastCall != "" {
				t.Error("a rejected request reached the service")
			}
		})
	}
}

func TestMultipartSignPartsBounds(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	tooMany := make([]int, 65)
	for i := range tooMany {
		tooMany[i] = i + 1
	}

	for name, numbers := range map[string][]int{"empty": {}, "over sixty-four": tooMany} {
		t.Run(name, func(t *testing.T) {
			h := newAuthHarness(t, user)
			service := &fakeMultipart{}
			withMultipart(t, h, service)

			res, body := h.call(t, http.MethodPost, "/api/multipart/"+testUploadID+"/parts/sign",
				map[string]any{"part_numbers": numbers},
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusUnprocessableEntity {
				t.Fatalf("status: got %d, want 422 (%v)", res.StatusCode, body)
			}
			if service.lastCall != "" {
				t.Error("a rejected request reached the service")
			}
		})
	}
}

func TestMultipartSignPartsResponse(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)
	withMultipart(t, h, &fakeMultipart{signed: []multipart.SignedPart{
		{PartNumber: 2, URL: "https://bucket.example/part2", ExpiresIn: 1800},
	}})

	res, body := h.call(t, http.MethodPost, "/api/multipart/"+testUploadID+"/parts/sign",
		map[string]any{"part_numbers": []int{2}},
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	parts, _ := body["parts"].([]any)
	if len(parts) != 1 {
		t.Fatalf("parts: %v", body)
	}
	part, _ := parts[0].(map[string]any)
	if part["part_number"] != 2.0 || part["url"] != "https://bucket.example/part2" || part["expires_in"] != 1800.0 {
		t.Errorf("part: %v", part)
	}
}

// The status code is load-bearing: frontend/js/multipart-upload.js falls back
// to the legacy upload on a 503 and on nothing else, so a bucket outage has to
// be a 503 and a client mistake must not be.
func TestMultipartErrorMapping(t *testing.T) {
	cases := []struct {
		name   string
		err    error
		status int
		detail string
	}{
		{"missing upload", uploads.ErrNotFound, http.StatusNotFound, "Upload nao encontrado"},
		{"quota", uploads.ErrStorageQuota, http.StatusBadRequest, ""},
		{"too many incomplete", uploads.ErrTooManyIncomplete, http.StatusBadRequest, ""},
		{"idempotency conflict", uploads.ErrIdempotencyConflict, http.StatusBadRequest, ""},
		{"rejected declaration", multipart.ErrRejected, http.StatusBadRequest, ""},
		{"not uploadable", multipart.ErrNotUploadable, http.StatusBadRequest, ""},
		{"unsafe key", objectstore.ErrInvalidKey, http.StatusBadRequest, ""},
		{"bucket unreachable", errors.New("dial tcp: connection refused"),
			http.StatusServiceUnavailable, "Armazenamento temporariamente indisponivel"},
	}
	user := testUser(t, regularID, "regular", users.RoleUser)

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			h := newAuthHarness(t, user)
			withMultipart(t, h, &fakeMultipart{err: tc.err})

			res, body := h.call(t, http.MethodGet, "/api/multipart/"+testUploadID, nil,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != tc.status {
				t.Fatalf("status: got %d, want %d (%v)", res.StatusCode, tc.status, body)
			}
			if tc.detail != "" && body["detail"] != tc.detail {
				t.Errorf("detail: got %v, want %q", body["detail"], tc.detail)
			}
			// An internal failure must not be echoed to the client.
			if detail, _ := body["detail"].(string); detail == tc.err.Error() &&
				tc.status == http.StatusServiceUnavailable {
				t.Errorf("the internal error leaked: %v", detail)
			}
		})
	}
}

// Direct upload is a flag. With it off the routes must not exist, so the edge
// keeps sending them to the Python app rather than getting a 401 from here.
func TestMultipartRoutesAbsentWhenDisabled(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)
	// The harness builds a server with no multipart service, as main.go does
	// when HIDEVIDEO_DIRECT_R2_UPLOAD is off.

	for _, tc := range []struct{ method, path string }{
		{http.MethodPost, "/api/multipart/start"},
		{http.MethodGet, "/api/multipart/" + testUploadID},
		{http.MethodDelete, "/api/multipart/" + testUploadID},
	} {
		res, body := h.call(t, tc.method, tc.path, map[string]any{},
			withCookie("adv_session", h.token(t, user, nil)))
		if res.StatusCode != http.StatusNotFound {
			t.Errorf("%s %s: got %d, want 404 (%v)", tc.method, tc.path, res.StatusCode, body)
		}
	}
}

// Completion assembles the object and hands it to a worker for the probe. The
// response reports uploaded_unverified, because the facts do not exist yet.
func TestMultipartComplete(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)
	service := &fakeMultipart{completed: uploads.Record{
		UploadID: testUploadID, MultipartState: uploads.StateUnverified, Size: 41943040,
	}}
	withMultipart(t, h, service)

	res, body := h.call(t, http.MethodPost, "/api/multipart/"+testUploadID+"/complete",
		map[string]any{"parts": []any{
			map[string]any{"part_number": 2, "etag": `"bbb"`},
			map[string]any{"part_number": 1, "etag": "aaa"},
		}}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if body["upload_id"] != testUploadID || body["size"] != 41943040.0 {
		t.Errorf("body: %v", body)
	}
	// Honest about where the upload got to.
	if body["state"] != uploads.StateUnverified {
		t.Errorf("state: got %v, want %s", body["state"], uploads.StateUnverified)
	}
	// The key stays so a client reading it gets an empty object, not a
	// missing field — but the probe has not run.
	facts, present := body["media_info"]
	if !present {
		t.Error("media_info should be present and empty")
	}
	if items, _ := facts.(map[string]any); len(items) != 0 {
		t.Errorf("media_info should be empty until the probe runs, got %v", facts)
	}
	if len(service.parts) != 2 {
		t.Errorf("parts: %v", service.parts)
	}
	if service.lastUser != regularID {
		t.Errorf("owner: got %q, want the session's user", service.lastUser)
	}
}

func TestMultipartCompleteValidatesThePartList(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	for name, parts := range map[string]any{
		"empty":  []any{},
		"absent": nil,
	} {
		t.Run(name, func(t *testing.T) {
			h := newAuthHarness(t, user)
			service := &fakeMultipart{}
			withMultipart(t, h, service)

			res, body := h.call(t, http.MethodPost, "/api/multipart/"+testUploadID+"/complete",
				map[string]any{"parts": parts}, withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusUnprocessableEntity {
				t.Fatalf("status: got %d, want 422 (%v)", res.StatusCode, body)
			}
			if service.lastCall != "" {
				t.Error("a rejected request reached the service")
			}
		})
	}
}

// An assembled object whose verdict request did not go out is not a failure:
// the bytes are recorded and the sweep will ask again.
func TestMultipartCompleteSucceedsWhenValidationCouldNotStart(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)
	withMultipart(t, h, &fakeMultipart{
		completed: uploads.Record{UploadID: testUploadID, MultipartState: uploads.StateUnverified},
		err:       multipart.ErrValidationNotStarted,
	})

	res, body := h.call(t, http.MethodPost, "/api/multipart/"+testUploadID+"/complete",
		map[string]any{"parts": []any{map[string]any{"part_number": 1, "etag": "a"}}},
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if body["state"] != uploads.StateUnverified {
		t.Errorf("state: %v", body["state"])
	}
}

// /health/ready advertises what this process can actually serve. Reporting
// direct upload as unavailable while the routes are mounted would send an
// operator looking in the wrong place.
func TestReadinessReportsDirectUploadState(t *testing.T) {
	h := newAuthHarness(t)

	_, body := h.call(t, http.MethodGet, "/health/ready", nil)
	if body["direct_r2_upload"] != false {
		t.Errorf("with no multipart service: got %v, want false", body["direct_r2_upload"])
	}

	withMultipart(t, h, &fakeMultipart{})
	_, body = h.call(t, http.MethodGet, "/health/ready", nil)
	if body["direct_r2_upload"] != true {
		t.Errorf("with the routes mounted: got %v, want true", body["direct_r2_upload"])
	}
}

// Pydantic bounds size and the idempotency key on the request model, so the
// Python route answers 422 for them before any business rule runs. A client
// that distinguishes "malformed request" from "refused request" sees the same
// thing from either stack.
func TestMultipartStartFieldBoundsAre422(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	cases := map[string]map[string]any{
		"size over the model ceiling": {
			"filename": "a.mp4", "size": 400 << 20, "kind": "video",
			"idempotency_key": "idem-key-12345678"},
		"idempotency key too short": {
			"filename": "a.mp4", "size": 1 << 20, "kind": "video",
			"idempotency_key": "short"},
		"idempotency key with unsafe characters": {
			"filename": "a.mp4", "size": 1 << 20, "kind": "video",
			"idempotency_key": "has/a/slash/in/it"},
	}

	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			h := newAuthHarness(t, user)
			h.server.cfg.Uploads.MaxVideoBytes = 300 << 20
			service := &fakeMultipart{}
			withMultipart(t, h, service)

			res, decoded := h.call(t, http.MethodPost, "/api/multipart/start", body,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusUnprocessableEntity {
				t.Fatalf("status: got %d, want 422 (%v)", res.StatusCode, decoded)
			}
			if service.lastCall != "" {
				t.Error("a malformed request reached the service")
			}
		})
	}
}

// A refusal a user can act on must read as a sentence, not as a Go error
// chain: these strings go straight into the browser.
func TestMultipartErrorsAreUserFacing(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	cases := map[error]string{
		uploads.ErrStorageQuota:        "Storage quota exceeded",
		uploads.ErrTooManyIncomplete:   "Too many incomplete uploads for this account",
		uploads.ErrIdempotencyConflict: "Idempotency key conflicts with another upload declaration",
		multipart.ErrNotUploadable:     "Multipart upload is not in an uploadable state",
		&multipart.RejectedError{Message: "Unsupported media type for multipart upload"}: "Unsupported media type for multipart upload",
	}

	for err, want := range cases {
		t.Run(want, func(t *testing.T) {
			h := newAuthHarness(t, user)
			withMultipart(t, h, &fakeMultipart{err: err})

			_, body := h.call(t, http.MethodGet, "/api/multipart/"+testUploadID, nil,
				withCookie("adv_session", h.token(t, user, nil)))

			if body["detail"] != want {
				t.Errorf("detail: got %v, want %q", body["detail"], want)
			}
		})
	}
}

// The client polls this endpoint after completing an upload, so the verdict
// has to be readable from it — both outcomes.
func TestMultipartStatusCarriesTheVerdict(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)

	t.Run("accepted", func(t *testing.T) {
		h := newAuthHarness(t, user)
		withMultipart(t, h, &fakeMultipart{view: multipart.View{
			UploadID: testUploadID, State: uploads.StateAvailable,
			MediaFacts: map[string]any{"width": 320.0, "height": 240.0},
		}})

		_, body := h.call(t, http.MethodGet, "/api/multipart/"+testUploadID, nil,
			withCookie("adv_session", h.token(t, user, nil)))

		facts, _ := body["media_info"].(map[string]any)
		if facts["width"] != 320.0 {
			t.Errorf("media_info: %v", body["media_info"])
		}
	})

	t.Run("rejected", func(t *testing.T) {
		h := newAuthHarness(t, user)
		withMultipart(t, h, &fakeMultipart{view: multipart.View{
			UploadID: testUploadID, State: uploads.StateRejected,
			ValidationError: "ValueError: Media signature does not match its declared format",
		}})

		_, body := h.call(t, http.MethodGet, "/api/multipart/"+testUploadID, nil,
			withCookie("adv_session", h.token(t, user, nil)))

		if body["state"] != uploads.StateRejected {
			t.Errorf("state: %v", body["state"])
		}
		// The reason is what the client shows the person who uploaded it.
		if detail, _ := body["validation_error"].(string); detail == "" {
			t.Errorf("validation_error: %v", body["validation_error"])
		}
	})

	t.Run("still waiting", func(t *testing.T) {
		h := newAuthHarness(t, user)
		withMultipart(t, h, &fakeMultipart{view: multipart.View{
			UploadID: testUploadID, State: uploads.StateUnverified,
		}})

		_, body := h.call(t, http.MethodGet, "/api/multipart/"+testUploadID, nil,
			withCookie("adv_session", h.token(t, user, nil)))

		// Nothing to say yet, so nothing is said.
		if _, present := body["media_info"]; present {
			t.Errorf("media_info should be absent while the probe has not run: %v", body)
		}
	})
}
