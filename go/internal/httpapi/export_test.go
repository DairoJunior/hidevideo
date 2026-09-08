package httpapi

import (
	"net/http"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

type fakePresigner struct {
	key         string
	contentType string
	disposition string
	err         error
}

func (f *fakePresigner) PresignGetAs(key string, _ time.Duration, contentType, disposition string) (string, error) {
	f.key, f.contentType, f.disposition = key, contentType, disposition
	if f.err != nil {
		return "", f.err
	}
	return "https://bucket.example/" + key + "?X-Amz-Signature=abc", nil
}

func withExport(t *testing.T, h *harness, store *fakeUploads, presigner *fakePresigner) {
	t.Helper()
	h.server.uploads = store
	h.server.presigner = presigner
	h.handler = h.server.Handler()
}

func completedJob(ownerID, objectKey string, isImage bool) jobs.Snapshot {
	return jobs.Snapshot{
		ID: testJobID, OwnerID: ownerID, UploadID: testVideoID, State: "completed",
		Percent: 100, ResultObjectKey: objectKey,
		Results: map[string]any{"is_image": isImage},
	}
}

func exportHarness(t *testing.T, user users.User, snapshot jobs.Snapshot, filename string) (*harness, *fakePresigner) {
	t.Helper()
	h := newAuthHarness(t, user)
	h.jobs.set(func(s *jobs.Snapshot) { *s = snapshot })
	store := &fakeUploads{byID: map[string]uploads.Record{
		testVideoID: {UploadID: testVideoID, OwnerID: user.ID, Filename: filename, ObjectKey: "uploads/o/u/original.mp4"},
	}}
	presigner := &fakePresigner{}
	withExport(t, h, store, presigner)
	return h, presigner
}

// The media never passes through the API: the route checks who is asking and
// redirects to a URL the client fetches straight from the bucket.
func TestExportRedirectsToASignedURL(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h, presigner := exportHarness(t, user,
		completedJob(user.ID, "results/o/j/attempt-0/output.mp4", false), "Meu Vídeo.mov")

	res, _ := h.call(t, http.MethodGet, "/api/export/"+testJobID, nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusFound {
		t.Fatalf("status: got %d, want 302", res.StatusCode)
	}
	location := res.Header.Get("Location")
	if !strings.Contains(location, "results/o/j/attempt-0/output.mp4") {
		t.Errorf("location: %s", location)
	}
	if presigner.key != "results/o/j/attempt-0/output.mp4" {
		t.Errorf("signed the wrong object: %s", presigner.key)
	}
	// A redirect cannot set the download header itself — the API never sees
	// the response — so it has to travel in the signed URL.
	if presigner.contentType != "video/mp4" {
		t.Errorf("content type: %q", presigner.contentType)
	}
	if !strings.HasPrefix(presigner.disposition, "attachment; ") {
		t.Errorf("disposition: %q", presigner.disposition)
	}
	// Named from what the user uploaded, as the Python route did.
	if !strings.Contains(presigner.disposition, `filename="approved_Meu V_deo.mp4"`) {
		t.Errorf("the ascii filename is wrong: %q", presigner.disposition)
	}
	// And the UTF-8 form so the accent survives in a browser that reads it.
	if !strings.Contains(presigner.disposition, "filename*=UTF-8''approved_Meu%20V%C3%ADdeo.mp4") {
		t.Errorf("the utf-8 filename is wrong: %q", presigner.disposition)
	}
	// A signed URL is a bearer credential with an expiry; nothing may cache it.
	if res.Header.Get("Cache-Control") != "no-store" {
		t.Errorf("cache-control: %q", res.Header.Get("Cache-Control"))
	}
}

func TestExportNamesImageResults(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h, presigner := exportHarness(t, user,
		completedJob(user.ID, "results/o/j/attempt-0/output.png", true), "photo.png")

	h.call(t, http.MethodGet, "/api/export/"+testJobID, nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if presigner.contentType != "image/png" {
		t.Errorf("content type: %q", presigner.contentType)
	}
	if !strings.Contains(presigner.disposition, "approved_photo.png") {
		t.Errorf("disposition: %q", presigner.disposition)
	}
}

// Stream is the same object without the download header, so a <video> or <img>
// can point straight at it.
func TestStreamRedirectsInline(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h, presigner := exportHarness(t, user,
		completedJob(user.ID, "results/o/j/attempt-0/output.mp4", false), "clip.mp4")

	res, _ := h.call(t, http.MethodGet, "/api/stream/"+testJobID, nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusFound {
		t.Fatalf("status: got %d, want 302", res.StatusCode)
	}
	if presigner.disposition != "" {
		t.Errorf("a stream must not force a download: %q", presigner.disposition)
	}
	if presigner.contentType != "video/mp4" {
		t.Errorf("content type: %q", presigner.contentType)
	}
}

func TestOriginalRedirectsToTheUpload(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, user)
	store := &fakeUploads{byID: map[string]uploads.Record{
		testVideoID: {UploadID: testVideoID, OwnerID: user.ID, ObjectKey: "uploads/o/u/original.png"},
	}}
	presigner := &fakePresigner{}
	withExport(t, h, store, presigner)

	res, _ := h.call(t, http.MethodGet, "/api/video/original/"+testVideoID, nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusFound {
		t.Fatalf("status: got %d, want 302", res.StatusCode)
	}
	if presigner.key != "uploads/o/u/original.png" {
		t.Errorf("signed: %q", presigner.key)
	}
	// An image preview has to render in an <img>, not download.
	if presigner.contentType != "image/png" || presigner.disposition != "" {
		t.Errorf("content type %q, disposition %q", presigner.contentType, presigner.disposition)
	}
}

// A job that has not finished has nothing to hand over, and the wording is
// what the client shows.
func TestExportRefusesAnUnfinishedJob(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	for _, state := range []string{"pending", "queued", "processing", "failed"} {
		t.Run(state, func(t *testing.T) {
			snapshot := completedJob(user.ID, "results/o/j/out.mp4", false)
			snapshot.State = state
			h, presigner := exportHarness(t, user, snapshot, "clip.mp4")

			res, body := h.call(t, http.MethodGet, "/api/export/"+testJobID, nil,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusBadRequest {
				t.Fatalf("status: got %d, want 400 (%v)", res.StatusCode, body)
			}
			if detail, _ := body["detail"].(string); !strings.Contains(detail, state) {
				t.Errorf("the refusal should name the state, got %q", detail)
			}
			if presigner.key != "" {
				t.Error("an unfinished job produced a signed URL")
			}
		})
	}
}

// Completed but with nothing recorded, or an artifact that has expired.
func TestExportWithoutAnArtifact(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h, presigner := exportHarness(t, user, completedJob(user.ID, "", false), "clip.mp4")

	res, body := h.call(t, http.MethodGet, "/api/export/"+testJobID, nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusNotFound || body["detail"] != "Output file not found" {
		t.Errorf("got %d %v", res.StatusCode, body)
	}
	if presigner.key != "" {
		t.Error("a missing artifact produced a signed URL")
	}
}

// Someone else's result is indistinguishable from one that does not exist.
func TestExportIsIDORSafe(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	const other = "99999999-9999-4999-8999-999999999999"

	for _, path := range []string{"/api/export/", "/api/stream/"} {
		t.Run(path, func(t *testing.T) {
			h, presigner := exportHarness(t, user,
				completedJob(other, "results/o/j/out.mp4", false), "clip.mp4")

			res, body := h.call(t, http.MethodGet, path+testJobID, nil,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusNotFound {
				t.Fatalf("status: got %d, want 404 (%v)", res.StatusCode, body)
			}
			if presigner.key != "" {
				t.Error("another user's result was signed")
			}
		})
	}

	t.Run("/api/video/original/", func(t *testing.T) {
		h := newAuthHarness(t, user)
		store := &fakeUploads{byID: map[string]uploads.Record{
			testVideoID: {UploadID: testVideoID, OwnerID: other, ObjectKey: "uploads/o/u/original.mp4"},
		}}
		presigner := &fakePresigner{}
		withExport(t, h, store, presigner)

		res, _ := h.call(t, http.MethodGet, "/api/video/original/"+testVideoID, nil,
			withCookie("adv_session", h.token(t, user, nil)))
		if res.StatusCode != http.StatusNotFound {
			t.Errorf("status: got %d, want 404", res.StatusCode)
		}
		if presigner.key != "" {
			t.Error("another user's upload was signed")
		}
	})
}

func TestExportRoutesRequireAuthentication(t *testing.T) {
	h := newAuthHarness(t)
	withExport(t, h, &fakeUploads{byID: map[string]uploads.Record{}}, &fakePresigner{})

	for _, path := range []string{
		"/api/export/" + testJobID, "/api/stream/" + testJobID,
		"/api/video/original/" + testVideoID,
	} {
		res, _ := h.call(t, http.MethodGet, path, nil)
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s: got %d, want 401", path, res.StatusCode)
		}
	}
}

// A rescale is ffmpeg work and cannot answer inside a plain navigation, so the
// edge sends it to Python. Reaching here means the edge and this build
// disagree, which must be said rather than silently returning the wrong file.
func TestExportRefusesARescale(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h, presigner := exportHarness(t, user,
		completedJob(user.ID, "results/o/j/out.mp4", false), "clip.mp4")

	res, _ := h.call(t, http.MethodGet, "/api/export/"+testJobID+"?resolution=1080x1920", nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusNotImplemented {
		t.Fatalf("status: got %d, want 501", res.StatusCode)
	}
	if presigner.key != "" {
		t.Error("a rescale request was answered with the unscaled file")
	}

	// "original" is the normal case and must still work.
	res, _ = h.call(t, http.MethodGet, "/api/export/"+testJobID+"?resolution=original", nil,
		withCookie("adv_session", h.token(t, user, nil)))
	if res.StatusCode != http.StatusFound {
		t.Errorf("resolution=original: got %d, want 302", res.StatusCode)
	}
}

// An upload whose name would break the header must not be able to inject one.
func TestExportSanitisesTheFilename(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	hostile := "ev\"il\r\nX-Injected: 1.mp4"
	h, presigner := exportHarness(t, user,
		completedJob(user.ID, "results/o/j/out.mp4", false), hostile)

	h.call(t, http.MethodGet, "/api/export/"+testJobID, nil,
		withCookie("adv_session", h.token(t, user, nil)))

	for _, forbidden := range []string{"\r", "\n", `"il`} {
		if strings.Contains(presigner.disposition, forbidden) {
			t.Errorf("the disposition carries %q: %q", forbidden, presigner.disposition)
		}
	}
	// The signed URL escapes it too, so nothing reaches the bucket raw.
	if _, err := url.ParseQuery("d=" + percentEncode(hostile)); err != nil {
		t.Errorf("the utf-8 form is not a valid query value: %v", err)
	}
}
