package dispatch

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func testJob() Job {
	return Job{
		JobID:    "546ceac3-f9c9-4d4e-bbe3-bf3ae1bc3e76",
		OwnerID:  "83da1ef5-5ff0-4a57-a155-9185633ec722",
		VideoID:  "4033aa11-9a72-4e5b-864a-9b3f5c0e9762",
		InputKey: "uploads/83da1ef5/4033aa11/original.png",
		Config:   map[string]any{"hide_mode": "hide_image_1", "eps": 0.0156},
		Attempt:  0,
	}
}

// capture records what the platform actually received.
type capture struct {
	method string
	path   string
	header http.Header
	body   map[string]any
}

func stub(t *testing.T, status int, reply string, got *capture) *httptest.Server {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got.method, got.path, got.header = r.Method, r.URL.Path, r.Header.Clone()
		raw, _ := io.ReadAll(io.LimitReader(r.Body, 1<<20))
		_ = json.Unmarshal(raw, &got.body)
		w.WriteHeader(status)
		_, _ = w.Write([]byte(reply))
	}))
	t.Cleanup(server.Close)
	return server
}

func runpodFor(t *testing.T, url string) *Runpod {
	t.Helper()
	worker, err := NewRunpod(Config{Token: "runpod-token", PoolURLs: map[string]string{"cpu": url}})
	if err != nil {
		t.Fatalf("new: %v", err)
	}
	return worker
}

// The request shape is the platform's public contract — the SDK prints exactly
// this as the invocation snippet for a deployment. A body whose keys do not
// match the handler's keyword arguments is a task that fails inside the worker
// rather than at the call.
func TestDispatchSendsTheDocumentedRequest(t *testing.T) {
	var got capture
	server := stub(t, http.StatusOK, `{"id":"runpod-task-9","status":"IN_QUEUE"}`, &got)

	taskID, err := runpodFor(t, server.URL).Dispatch(context.Background(), "cpu", testJob())
	if err != nil {
		t.Fatalf("dispatch: %v", err)
	}
	if taskID != "runpod-task-9" {
		t.Errorf("task id: got %q", taskID)
	}

	if got.method != http.MethodPost {
		t.Errorf("method: got %s", got.method)
	}
	if auth := got.header.Get("Authorization"); auth != "Bearer runpod-token" {
		t.Errorf("authorization: got %q", auth)
	}
	if ct := got.header.Get("Content-Type"); ct != "application/json" {
		t.Errorf("content type: got %q", ct)
	}

	// The keyword arguments of process_cpu / process_cuda / process_whisper.
	input, _ := got.body["input"].(map[string]any)
	for _, key := range []string{"job_id", "owner_id", "video_id", "input_key", "config", "attempt"} {
		if _, ok := input[key]; !ok {
			t.Errorf("body is missing %q, which the handler takes as a keyword argument: %v",
				key, got.body)
		}
	}
	// The worker holds no database credentials, so the input location has to
	// travel with the job.
	if input["input_key"] != "uploads/83da1ef5/4033aa11/original.png" {
		t.Errorf("input_key: got %v", input["input_key"])
	}
	config, _ := input["config"].(map[string]any)
	if config["hide_mode"] != "hide_image_1" {
		t.Errorf("config did not survive: %v", got.body["config"])
	}
}

// Each pool is its own deployment with its own image; sending a CUDA job to
// the CPU pool would run it without a GPU.
func TestDispatchTargetsThePoolsDeployment(t *testing.T) {
	var cpu, cuda capture
	cpuServer := stub(t, http.StatusOK, `{"id":"a"}`, &cpu)
	cudaServer := stub(t, http.StatusOK, `{"id":"b"}`, &cuda)

	worker, err := NewRunpod(Config{Token: "t", PoolURLs: map[string]string{
		"cpu": cpuServer.URL, "cuda": cudaServer.URL,
	}})
	if err != nil {
		t.Fatalf("new: %v", err)
	}

	if _, err := worker.Dispatch(context.Background(), "cuda", testJob()); err != nil {
		t.Fatalf("dispatch: %v", err)
	}
	if cuda.method == "" {
		t.Error("the cuda deployment was not called")
	}
	if cpu.method != "" {
		t.Error("the cpu deployment was called for a cuda job")
	}
}

// A pool that has not been stood up must refuse the job rather than accept and
// lose it.
func TestDispatchRefusesAnUnconfiguredPool(t *testing.T) {
	var got capture
	server := stub(t, http.StatusOK, `{}`, &got)

	_, err := runpodFor(t, server.URL).Dispatch(context.Background(), "whisper", testJob())
	if !errors.Is(err, ErrNoPool) {
		t.Errorf("got %v, want ErrNoPool", err)
	}
}

func TestDispatchReportsRejection(t *testing.T) {
	cases := map[int]string{
		http.StatusUnauthorized:        `{"error":"invalid token"}`,
		http.StatusNotFound:            `stub not found`,
		http.StatusInternalServerError: `{"error":"boom"}`,
		http.StatusTooManyRequests:     `{"error":"rate limited"}`,
	}
	for status, reply := range cases {
		t.Run(http.StatusText(status), func(t *testing.T) {
			var got capture
			server := stub(t, status, reply, &got)

			_, err := runpodFor(t, server.URL).Dispatch(context.Background(), "cpu", testJob())
			if !errors.Is(err, ErrUnavailable) {
				t.Fatalf("got %v, want ErrUnavailable", err)
			}
			// The body usually says why — a bad token, an undeployed stub —
			// and that belongs in the log.
			if !strings.Contains(err.Error(), http.StatusText(status)) {
				t.Errorf("the error should name the status, got %v", err)
			}
		})
	}
}

// Runpod documents an id in every accepted asynchronous response. Missing or
// malformed ids are failures so the reconciler can retry the dispatch.
func TestDispatchRejectsAnUnknownResponseShape(t *testing.T) {
	for name, reply := range map[string]string{
		"empty":       ``,
		"not json":    `queued`,
		"no id field": `{"ok":true}`,
		"id":          `{"id":"task-77"}`,
	} {
		t.Run(name, func(t *testing.T) {
			var got capture
			server := stub(t, http.StatusOK, reply, &got)

			taskID, err := runpodFor(t, server.URL).Dispatch(context.Background(), "cpu", testJob())
			if name != "id" && !errors.Is(err, ErrUnavailable) {
				t.Fatalf("got %v, want ErrUnavailable", err)
			}
			if name == "id" && (err != nil || taskID != "task-77") {
				t.Errorf("task id: got %q", taskID)
			}
		})
	}
}

func TestDispatchReportsAnUnreachablePlatform(t *testing.T) {
	worker, err := NewRunpod(Config{
		Token: "t", PoolURLs: map[string]string{"cpu": "http://127.0.0.1:1"},
		HTTPTimeout: time.Second,
	})
	if err != nil {
		t.Fatalf("new: %v", err)
	}
	if _, err := worker.Dispatch(context.Background(), "cpu", testJob()); !errors.Is(err, ErrUnavailable) {
		t.Errorf("got %v, want ErrUnavailable", err)
	}
}

// A hung platform must not pin the request goroutine that is waiting on it.
func TestDispatchTimesOut(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(2 * time.Second)
	}))
	t.Cleanup(server.Close)

	worker, err := NewRunpod(Config{
		Token: "t", PoolURLs: map[string]string{"cpu": server.URL},
		HTTPTimeout: 100 * time.Millisecond,
	})
	if err != nil {
		t.Fatalf("new: %v", err)
	}

	start := time.Now()
	if _, err := worker.Dispatch(context.Background(), "cpu", testJob()); !errors.Is(err, ErrUnavailable) {
		t.Errorf("got %v, want ErrUnavailable", err)
	}
	if elapsed := time.Since(start); elapsed > time.Second {
		t.Errorf("the call took %v; the timeout did not apply", elapsed)
	}
}

func TestNewRunpodRejectsIncompleteConfig(t *testing.T) {
	cases := map[string]Config{
		"no token":    {PoolURLs: map[string]string{"cpu": "http://x"}},
		"blank token": {Token: "  ", PoolURLs: map[string]string{"cpu": "http://x"}},
		"no pools":    {Token: "t"},
		"blank pool":  {Token: "t", PoolURLs: map[string]string{"cpu": "  "}},
	}
	for name, cfg := range cases {
		if _, err := NewRunpod(cfg); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
