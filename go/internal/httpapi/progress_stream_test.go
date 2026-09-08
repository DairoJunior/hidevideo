package httpapi

import (
	"bufio"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/progress"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// listen starts a real server. The streaming endpoints need one:
// httptest.NewRecorder buffers everything until the handler returns, which for
// a progress stream is exactly the thing being tested.
func (h *harness) listen(t *testing.T) *httptest.Server {
	t.Helper()
	server := httptest.NewServer(h.handler)
	t.Cleanup(server.Close)
	return server
}

// readFrame reads one SSE data: frame, skipping comments and the retry line.
func readFrame(t *testing.T, reader *bufio.Reader) map[string]any {
	t.Helper()
	for {
		line, err := reader.ReadString('\n')
		if err != nil {
			t.Fatalf("read: %v", err)
		}
		line = strings.TrimRight(line, "\r\n")
		switch {
		case strings.HasPrefix(line, "data: "):
			var frame map[string]any
			if err := json.Unmarshal([]byte(strings.TrimPrefix(line, "data: ")), &frame); err != nil {
				t.Fatalf("frame is not JSON: %q", line)
			}
			return frame
		case line == "", strings.HasPrefix(line, ":"), strings.HasPrefix(line, "retry:"):
			continue
		default:
			t.Fatalf("unexpected line in the event stream: %q", line)
		}
	}
}

// expectStreamEnd drains what is left and asserts the server closed the
// connection without sending another frame. The last frame's trailing blank
// line is still buffered, so this cannot simply assert that one more read
// fails.
func expectStreamEnd(t *testing.T, reader *bufio.Reader) {
	t.Helper()
	for {
		line, err := reader.ReadString('\n')
		if err == io.EOF {
			return
		}
		if err != nil {
			t.Fatalf("read: %v", err)
		}
		if strings.HasPrefix(line, "data: ") {
			t.Fatalf("the stream sent another frame after ending: %q", line)
		}
	}
}

func openSSE(t *testing.T, server *httptest.Server, token, jobID string) (*http.Response, *bufio.Reader) {
	t.Helper()
	req, err := http.NewRequest(http.MethodGet, server.URL+"/api/progress/"+jobID+"/events", nil)
	if err != nil {
		t.Fatalf("request: %v", err)
	}
	req.AddCookie(&http.Cookie{Name: "adv_session", Value: token})
	res, err := server.Client().Do(req)
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	t.Cleanup(func() { res.Body.Close() })
	return res, bufio.NewReader(res.Body)
}

func TestSSEStreamsProgress(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	server := h.listen(t)

	res, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)

	if got := res.Header.Get("Content-Type"); got != "text/event-stream" {
		t.Errorf("content type: got %q", got)
	}
	// Buffering an event stream at a proxy defeats the point of it.
	if got := res.Header.Get("X-Accel-Buffering"); got != "no" {
		t.Errorf("X-Accel-Buffering: got %q, want no", got)
	}
	if got := res.Header.Get("Cache-Control"); got != "no-store" {
		t.Errorf("Cache-Control: got %q, want no-store", got)
	}

	// A client attaching mid-job must see where the job actually is, not zero.
	first := readFrame(t, reader)
	if first["percent"] != 40.0 || first["status"] != "processing" {
		t.Fatalf("initial frame: got %v", first)
	}
	if first["job_id"] != testJobID || first["frame_current"] != 8.0 {
		t.Errorf("initial frame: got %v", first)
	}

	// The point of the broker: a worker callback wakes the stream immediately
	// rather than on the next poll.
	h.jobs.set(func(s *jobs.Snapshot) { s.Percent = 75; s.Stage = "PGD step 15/20" })
	h.broker.Publish(progress.Signal{JobID: testJobID})

	second := readFrame(t, reader)
	if second["percent"] != 75.0 || second["stage"] != "PGD step 15/20" {
		t.Fatalf("second frame: got %v", second)
	}

	h.jobs.set(func(s *jobs.Snapshot) { s.State = "completed"; s.Percent = 100 })
	h.broker.Publish(progress.Signal{JobID: testJobID})

	final := readFrame(t, reader)
	if final["status"] != "completed" || final["percent"] != 100.0 {
		t.Fatalf("final frame: got %v", final)
	}
	// The stream ends itself once the job is terminal, so a finished job does
	// not hold a connection open forever.
	expectStreamEnd(t, reader)
	if h.broker.Subscribers(testJobID) != 0 {
		t.Error("the subscription was not released when the stream ended")
	}
}

// A stage change at the same percentage is exactly the update a waiting user
// wants; the Python loop only sent on a percentage change.
func TestSSESendsOnAStageChangeAtTheSamePercent(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)
	readFrame(t, reader)

	h.jobs.set(func(s *jobs.Snapshot) { s.Stage = "finalizando" })
	h.broker.Publish(progress.Signal{JobID: testJobID})

	if frame := readFrame(t, reader); frame["stage"] != "finalizando" {
		t.Errorf("frame: got %v", frame)
	}
}

// An already-finished job gets one frame and a closed stream, not a hang.
func TestSSEOnAFinishedJobEndsImmediately(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = runningJob(adminID)
		s.State = "failed"
		s.Percent = 30
		s.Error = strptr("model_artifact_missing:yolov8n.pt")
	})
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)

	frame := readFrame(t, reader)
	if frame["status"] != "failed" || frame["error"] != "model_artifact_missing:yolov8n.pt" {
		t.Fatalf("frame: got %v", frame)
	}
	expectStreamEnd(t, reader)
}

// A running job carries no error key at all, matching the Python message.
func TestStreamOmitsErrorWhileRunning(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)
	if frame := readFrame(t, reader); frame["error"] != nil {
		t.Errorf("a running job should carry no error, got %v", frame)
	}
}

// The same leak on the streaming path.
func TestSSEWithholdsTheFailureReason(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = runningJob(regularID)
		s.State = "failed"
		s.Error = strptr("model_artifact_missing:yolov8n.pt")
	})
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, regular, nil), testJobID)

	frame := readFrame(t, reader)
	// The stream is subject to the same rule as the read routes: a regular user
	// gets a whitelisted sentence or a generic one, never the diagnostic.
	if frame["error"] != "Não foi possível concluir o processamento." {
		t.Errorf("error: got %v", frame["error"])
	}
}

// The counterpart, so the strict rule cannot quietly become "nobody sees
// anything": an admin still gets the diagnostic verbatim, which is the whole
// point of being one here.
func TestSSEGivesAnAdminTheRealFailureReason(t *testing.T) {
	const reason = "model_artifact_missing:yolov8n.pt"
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = runningJob(adminID)
		s.State = "failed"
		s.Error = strptr(reason)
	})
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)

	if frame := readFrame(t, reader); frame["error"] != reason {
		t.Errorf("an admin got %v, want the real reason", frame["error"])
	}
}

func TestSSEMasksTheStageForRegularUsers(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(regularID) })
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, regular, nil), testJobID)

	frame := readFrame(t, reader)
	if frame["stage"] != "Inserindo elementos de proteção" {
		t.Errorf("stage: got %v", frame["stage"])
	}
	raw, _ := json.Marshal(frame)
	for _, secret := range []string{"PGD", "YOLO"} {
		if strings.Contains(string(raw), secret) {
			t.Errorf("the stream leaked %q: %s", secret, raw)
		}
	}
}

// A job that disappears mid-stream gets Python's not_found message rather than
// a silently dropped connection.
func TestSSEReportsAVanishedJob(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)
	readFrame(t, reader)

	h.jobs.fail(jobs.ErrNotFound)
	h.broker.Publish(progress.Signal{JobID: testJobID})

	frame := readFrame(t, reader)
	if frame["status"] != "not_found" || frame["error"] != "Job "+testJobID+" not found" {
		t.Errorf("frame: got %v", frame)
	}
}

// --- websocket ------------------------------------------------------------

func dialWS(t *testing.T, server *httptest.Server, token, jobID string, header http.Header) (*websocket.Conn, *http.Response, error) {
	t.Helper()
	target, err := url.Parse(server.URL)
	if err != nil {
		t.Fatalf("parse: %v", err)
	}
	target.Scheme = "ws"
	target.Path = "/ws/progress/" + jobID

	if header == nil {
		header = http.Header{}
	}
	header.Set("Cookie", "adv_session="+token)
	return websocket.DefaultDialer.Dial(target.String(), header)
}

func readWS(t *testing.T, conn *websocket.Conn) map[string]any {
	t.Helper()
	if err := conn.SetReadDeadline(time.Now().Add(5 * time.Second)); err != nil {
		t.Fatalf("deadline: %v", err)
	}
	var frame map[string]any
	if err := conn.ReadJSON(&frame); err != nil {
		t.Fatalf("read: %v", err)
	}
	return frame
}

// The existing frontend/js/websocket.js talks to this endpoint, so the message
// shape has to be the one it already parses.
func TestWebSocketStreamsProgress(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	server := h.listen(t)

	conn, _, err := dialWS(t, server, h.token(t, admin, nil), testJobID, nil)
	if err != nil {
		t.Fatalf("dial: %v", err)
	}
	defer conn.Close()

	first := readWS(t, conn)
	for _, key := range []string{"job_id", "status", "percent", "stage", "frame_current", "frame_total", "message"} {
		if _, ok := first[key]; !ok {
			t.Errorf("the message is missing %q, which the legacy client reads: %v", key, first)
		}
	}
	if first["percent"] != 40.0 {
		t.Errorf("initial frame: got %v", first)
	}

	h.jobs.set(func(s *jobs.Snapshot) { s.Percent = 100; s.State = "completed" })
	h.broker.Publish(progress.Signal{JobID: testJobID})

	final := readWS(t, conn)
	if final["status"] != "completed" {
		t.Fatalf("final frame: got %v", final)
	}

	// A clean close, not a dropped connection: the legacy client treats an
	// error as a reason to fall back to polling.
	_ = conn.SetReadDeadline(time.Now().Add(5 * time.Second))
	_, _, err = conn.ReadMessage()
	if !websocket.IsCloseError(err, websocket.CloseNormalClosure) {
		t.Errorf("expected a normal close, got %v", err)
	}
}

func TestWebSocketRequiresAuthenticationBeforeUpgrading(t *testing.T) {
	h := newAuthHarness(t)
	server := h.listen(t)

	conn, res, err := dialWS(t, server, "not-a-token", testJobID, nil)
	if err == nil {
		conn.Close()
		t.Fatal("an unauthenticated client got a socket")
	}
	if res == nil || res.StatusCode != http.StatusUnauthorized {
		t.Errorf("expected a 401 handshake response, got %v", res)
	}
}

// The socket authenticates with the session cookie, so a page on another origin
// must not be able to open one. Starlette does not check this; the Go endpoint
// does.
func TestWebSocketRejectsAForeignOrigin(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	server := h.listen(t)

	conn, res, err := dialWS(t, server, h.token(t, admin, nil), testJobID,
		http.Header{"Origin": []string{"https://attacker.example"}})
	if err == nil {
		conn.Close()
		t.Fatal("a cross-origin client got a socket")
	}
	if res == nil || res.StatusCode != http.StatusForbidden {
		t.Errorf("expected a 403 handshake response, got %v", res)
	}
}

// The wiring that matters: a worker callback into /internal/jobs/* has to reach
// a connected stream without anything polling for it.
func TestWorkerCallbackWakesAConnectedStream(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })
	h.server.cfg.InternalToken = "worker-secret"
	h.handler = h.server.Handler()
	server := h.listen(t)

	_, reader := openSSE(t, server, h.token(t, admin, nil), testJobID)
	readFrame(t, reader)

	// What the store would have written, then the callback that reports it.
	h.jobs.set(func(s *jobs.Snapshot) { s.Percent = 62; s.Stage = "quase la" })

	body := strings.NewReader(`{"worker_id":"beam-cuda-1","percent":62,"stage":"quase la"}`)
	req, err := http.NewRequest(http.MethodPost,
		server.URL+"/internal/jobs/"+testJobID+"/progress", body)
	if err != nil {
		t.Fatalf("request: %v", err)
	}
	req.Header.Set("Authorization", "Bearer worker-secret")
	res, err := server.Client().Do(req)
	if err != nil {
		t.Fatalf("callback: %v", err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		t.Fatalf("callback: got %d", res.StatusCode)
	}

	frame := readFrame(t, reader)
	if frame["percent"] != 62.0 || frame["stage"] != "quase la" {
		t.Errorf("the callback did not reach the stream: %v", frame)
	}
}
