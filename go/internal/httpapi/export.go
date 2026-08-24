package httpapi

import (
	"errors"
	"log/slog"
	"net/http"
	"path"
	"strings"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// Presigner hands out time-limited URLs for objects in the bucket.
//
// The export routes never read the media themselves: they check who is asking,
// then redirect to a URL the client fetches straight from the bucket. That is
// what keeps a multi-gigabyte download off the API instance entirely, and it
// is the whole reason the signer exists.
type Presigner interface {
	PresignGetAs(key string, expires time.Duration, contentType, disposition string) (string, error)
}

// downloadTTL is how long a signed URL stays good.
//
// Short, because the URL is a bearer credential for one object: anyone holding
// it can read that file until it expires, so it wants to outlive a click and a
// slow connection, not an afternoon.
const downloadTTL = 15 * time.Minute

func (s *Server) registerExportRoutes(mux *http.ServeMux) {
	if s.jobReader == nil || s.uploads == nil || s.presigner == nil {
		return
	}
	mux.Handle("GET /api/export/{job_id}", s.requireUser(http.HandlerFunc(s.handleExport)))
	mux.Handle("GET /api/stream/{job_id}", s.requireUser(http.HandlerFunc(s.handleStream)))
	mux.Handle("GET /api/video/original/{video_id}",
		s.requireUser(http.HandlerFunc(s.handleOriginal)))
}

// handleExport redirects to the finished media as a download.
func (s *Server) handleExport(w http.ResponseWriter, r *http.Request) {
	// A rescale is ffmpeg work and belongs on a worker, which cannot answer
	// inside a plain navigation. Until that is a job, the edge sends this case
	// to the Python app; reaching here means the edge and this build disagree,
	// which is worth saying rather than silently ignoring the parameter and
	// handing back the wrong resolution.
	if resolution := r.URL.Query().Get("resolution"); resolution != "" && resolution != "original" {
		s.log.Warn("a rescale request reached the Go export route",
			slog.String("resolution", resolution))
		writeDetail(w, http.StatusNotImplemented,
			"Redimensionamento ainda não está disponível nesta rota.")
		return
	}

	snapshot, upload, ok := s.finishedJob(w, r)
	if !ok {
		return
	}

	name, contentType := exportNaming(snapshot, upload)
	// RFC 6266: the quoted form for anything a browser will accept, plus the
	// UTF-8 form so a non-ASCII original filename survives.
	disposition := "attachment; filename=\"" + asciiFilename(name) + "\"; filename*=UTF-8''" + percentEncode(name)

	s.redirectToObject(w, r, snapshot.ResultObjectKey, contentType, disposition)
}

// handleStream redirects to the same media for inline playback — no download
// header, so a <video> or <img> can point at it.
func (s *Server) handleStream(w http.ResponseWriter, r *http.Request) {
	snapshot, upload, ok := s.finishedJob(w, r)
	if !ok {
		return
	}
	_, contentType := exportNaming(snapshot, upload)
	s.redirectToObject(w, r, snapshot.ResultObjectKey, contentType, "")
}

// handleOriginal redirects to the media as it was uploaded, for the
// side-by-side comparison.
func (s *Server) handleOriginal(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	videoID := r.PathValue("video_id")

	upload, err := s.uploads.GetOwned(r.Context(), videoID, user.ID)
	if errors.Is(err, uploads.ErrNotFound) && user.IsAdmin() {
		upload, err = s.uploads.GetAny(r.Context(), videoID)
	}
	switch {
	case errors.Is(err, uploads.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "Video "+videoID+" not found")
		return
	case err != nil:
		s.log.Error("could not read the upload",
			slog.String("upload_id", videoID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not read the upload.")
		return
	}
	if upload.ObjectKey == "" {
		writeDetail(w, http.StatusNotFound, "Original file not found")
		return
	}

	s.redirectToObject(w, r, upload.ObjectKey, mediaTypeFor(upload.ObjectKey), "")
}

// finishedJob resolves a completed job the caller may read, along with the
// upload it came from.
func (s *Server) finishedJob(w http.ResponseWriter, r *http.Request) (jobs.Snapshot, uploads.Record, bool) {
	snapshot, user, ok := s.loadVisibleJob(w, r)
	if !ok {
		return jobs.Snapshot{}, uploads.Record{}, false
	}

	if snapshot.State != "completed" {
		// Matches Python's wording: the client shows this, and it is more
		// useful than a bare 404 for a job the user is watching.
		writeDetail(w, http.StatusBadRequest,
			"Job "+snapshot.ID+" is "+snapshot.State+", not completed")
		return jobs.Snapshot{}, uploads.Record{}, false
	}
	if snapshot.ResultObjectKey == "" {
		// Completed but nothing was recorded, or the artifact has expired out
		// from under it.
		writeDetail(w, http.StatusNotFound, "Output file not found")
		return jobs.Snapshot{}, uploads.Record{}, false
	}

	// The filename a user sees is built from what they uploaded. A missing
	// upload row is not fatal — the download still works, it is just named
	// generically.
	upload, err := s.uploads.GetAny(r.Context(), snapshot.UploadID)
	if err != nil && !errors.Is(err, uploads.ErrNotFound) {
		s.log.Warn("could not read the upload for its filename",
			slog.String("upload_id", snapshot.UploadID), slog.String("error", err.Error()))
	}
	_ = user
	return snapshot, upload, true
}

// redirectToObject signs a URL and sends the client to it.
func (s *Server) redirectToObject(w http.ResponseWriter, r *http.Request, key, contentType, disposition string) {
	signed, err := s.presigner.PresignGetAs(key, downloadTTL, contentType, disposition)
	if err != nil {
		s.log.Error("could not sign a download URL",
			slog.String("key", key), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not prepare the download.")
		return
	}

	// A signed URL is a bearer credential with an expiry, so nothing may keep
	// a copy of this response. The security-headers middleware already sets
	// no-store on every response, and this is the route where that matters
	// most.
	http.Redirect(w, r, signed, http.StatusFound)
}

// exportNaming builds the download filename and content type.
//
// approved_<original stem>.<ext>, matching what the Python route produced, so
// a user's downloads folder does not suddenly start looking different.
func exportNaming(snapshot jobs.Snapshot, upload uploads.Record) (string, string) {
	stem := "video"
	if upload.Filename != "" {
		stem = strings.TrimSuffix(path.Base(upload.Filename), path.Ext(upload.Filename))
	}
	if stem == "" {
		stem = "video"
	}

	if isImageResult(snapshot) {
		return "approved_" + stem + ".png", "image/png"
	}
	return "approved_" + stem + ".mp4", "video/mp4"
}

// isImageResult reads the flag the pipeline sets on an image job's results,
// falling back to the module id when the payload is absent.
func isImageResult(snapshot jobs.Snapshot) bool {
	if value, ok := snapshot.Results["is_image"].(bool); ok {
		return value
	}
	return strings.HasPrefix(mediaKeyExt(snapshot.ResultObjectKey), ".png")
}

func mediaKeyExt(key string) string { return strings.ToLower(path.Ext(key)) }

// mediaTypeFor picks a content type from the object's extension, so an image
// preview renders in an <img> rather than downloading.
func mediaTypeFor(key string) string {
	switch mediaKeyExt(key) {
	case ".png":
		return "image/png"
	case ".jpg", ".jpeg":
		return "image/jpeg"
	default:
		return "video/mp4"
	}
}

// asciiFilename is the fallback for the quoted filename parameter: anything
// outside printable ASCII, plus the quote and backslash that would break the
// header, becomes an underscore.
//
// Per rune rather than per byte, so an accented character becomes one
// underscore instead of one per byte of its encoding — the browsers that read
// this parameter are the ones that cannot read the UTF-8 form, and a name full
// of doubled underscores is what they would show.
func asciiFilename(name string) string {
	var b strings.Builder
	for _, r := range name {
		if r < 0x20 || r > 0x7e || r == '"' || r == '\\' {
			b.WriteByte('_')
			continue
		}
		b.WriteRune(r)
	}
	return b.String()
}

// percentEncode renders the RFC 5987 form of the filename.
func percentEncode(name string) string {
	const unreserved = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~"
	var b strings.Builder
	for i := range len(name) {
		c := name[i]
		if strings.IndexByte(unreserved, c) >= 0 {
			b.WriteByte(c)
			continue
		}
		b.WriteByte('%')
		const hex = "0123456789ABCDEF"
		b.WriteByte(hex[c>>4])
		b.WriteByte(hex[c&0x0f])
	}
	return b.String()
}
