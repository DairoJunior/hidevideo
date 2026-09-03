// Package dispatch hands a job to the worker platform.
//
// Runpod queue endpoints accept work over their documented asynchronous HTTP
// API. The platform owns the transient queue while Postgres remains the durable
// ledger and the callbacks in internal/httpapi bring state back.
//
package dispatch

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// Job is what a worker needs to start. The field names are the keyword
// keys consumed by engine/runpod_handler.py's pipeline adapter.
type Job struct {
	JobID    string         `json:"job_id"`
	OwnerID  string         `json:"owner_id"`
	VideoID  string         `json:"video_id"`
	InputKey string         `json:"input_key"`
	Config   map[string]any `json:"config"`
	Attempt  int            `json:"attempt"`
}

// ValidationTask asks a worker to inspect an assembled upload. The field names
// are consumed by the upload-validation adapter. It has its own endpoint.
type ValidationTask struct {
	UploadID     string `json:"upload_id"`
	ObjectKey    string `json:"object_key"`
	Kind         string `json:"kind"`
	ExpectedSize int64  `json:"expected_size"`
}

// ValidationTarget is the key its deployment URL is configured under. Not a
// pool name — validation runs on the CPU profile but is its own endpoint.
const ValidationTarget = "validate"

// MediaTask asks a worker to do one short piece of media work — an ffmpeg
// re-encode, a rescale, a face embedding. The field names are media_task's
// keys consumed by the media adapter.
//
// Everything the worker needs travels in params, because it holds no database
// credentials: the key to read, the key to write, and whatever the kind needs
// besides. The control plane resolved all of that when it opened the task.
type MediaTask struct {
	TaskID string         `json:"task_id"`
	Kind   string         `json:"kind"`
	Params map[string]any `json:"params"`
}

// The two media-task deployments. Both handlers are the same code; they differ
// only in the image they run in, because a face embedding needs torch and the
// ffmpeg kinds must not pay for it.
const (
	MediaCPUTarget  = "media-cpu"
	MediaCUDATarget = "media-cuda"
)

// MediaTargetForPool names the deployment a pool's media work runs on.
func MediaTargetForPool(pool string) string {
	if pool == "cuda" {
		return MediaCUDATarget
	}
	return MediaCPUTarget
}

// Dispatcher hands a job to a pool and returns the platform's id for it, when
// it gives one.
type Dispatcher interface {
	Dispatch(ctx context.Context, pool string, job Job) (taskID string, err error)
}

// ValidationDispatcher hands an upload to the validation queue. Narrow on
// purpose: the multipart service needs this and nothing else.
type ValidationDispatcher interface {
	DispatchValidation(ctx context.Context, task ValidationTask) (taskID string, err error)
}

// MediaDispatcher hands a media task to its pool's deployment. Narrow for the
// same reason: the media-task routes need this and nothing else.
type MediaDispatcher interface {
	DispatchMedia(ctx context.Context, pool string, task MediaTask) (taskID string, err error)
}

var (
	// ErrNoPool means nothing is configured to run this module's pool. A
	// deployment that has not stood up the whisper workers yet should say so
	// rather than accept the job and lose it.
	ErrNoPool = errors.New("dispatch: no worker pool is configured for this job")

	// ErrUnavailable covers every way the platform can fail to accept a job.
	// The caller cannot tell them apart usefully — the job did not start.
	ErrUnavailable = errors.New("dispatch: the worker platform did not accept the job")
)

// Runpod posts to a deployed queue endpoint's /run URL.
type Runpod struct {
	// urls maps a pool name to its endpoint's asynchronous invoke URL.
	urls  map[string]string
	token string
	http  *http.Client
}

// Config is the deployment wiring, one URL per worker profile.
type Config struct {
	Token       string
	PoolURLs    map[string]string
	HTTPTimeout time.Duration
}

// dispatchTimeout bounds an enqueue. Runpod accepts a task and returns; it does
// not wait for the work, so this is short on purpose — a slow enqueue is a
// platform problem and the caller is holding an HTTP request open.
const dispatchTimeout = 15 * time.Second

func NewRunpod(cfg Config) (*Runpod, error) {
	if strings.TrimSpace(cfg.Token) == "" {
		return nil, errors.New("dispatch: a worker API token is required")
	}
	urls := make(map[string]string, len(cfg.PoolURLs))
	for pool, url := range cfg.PoolURLs {
		if trimmed := strings.TrimSpace(url); trimmed != "" {
			urls[pool] = strings.TrimSuffix(trimmed, "/")
		}
	}
	if len(urls) == 0 {
		return nil, errors.New("dispatch: at least one pool URL is required")
	}
	timeout := cfg.HTTPTimeout
	if timeout <= 0 {
		timeout = dispatchTimeout
	}
	return &Runpod{urls: urls, token: cfg.Token, http: &http.Client{Timeout: timeout}}, nil
}

// Pools lists the pools this dispatcher can reach, for logging at boot.
func (b *Runpod) Pools() []string {
	pools := make([]string, 0, len(b.urls))
	for pool := range b.urls {
		pools = append(pools, pool)
	}
	return pools
}

// taskResponse is Runpod's successful asynchronous enqueue response.
type taskResponse struct {
	ID string `json:"id"`
}

func (b *Runpod) Dispatch(ctx context.Context, pool string, job Job) (string, error) {
	return b.post(ctx, pool, job)
}

// DispatchValidation enqueues an inspection.
func (b *Runpod) DispatchValidation(ctx context.Context, task ValidationTask) (string, error) {
	return b.post(ctx, ValidationTarget, task)
}

// DispatchMedia enqueues one media task onto the deployment for its pool.
func (b *Runpod) DispatchMedia(ctx context.Context, pool string, task MediaTask) (string, error) {
	return b.post(ctx, MediaTargetForPool(pool), task)
}

// post is the one place a task reaches the platform. target selects the
// deployment; the payload is serialised as the handler's keyword arguments.
type runpodPolicy struct {
	ExecutionTimeout int `json:"executionTimeout"`
	TTL              int `json:"ttl"`
}

type runpodRequest struct {
	Input  any          `json:"input"`
	Policy runpodPolicy `json:"policy"`
}

var targetExecutionTimeout = map[string]int{
	"cpu": 600_000, "cuda": 1_800_000, "whisper": 1_800_000,
	"validate": 300_000, "media-cpu": 900_000, "media-cuda": 300_000,
}

func (b *Runpod) post(ctx context.Context, target string, task any) (string, error) {
	url, ok := b.urls[target]
	if !ok {
		return "", fmt.Errorf("%w: %s", ErrNoPool, target)
	}

	timeout, ok := targetExecutionTimeout[target]
	if !ok {
		return "", fmt.Errorf("%w: %s", ErrNoPool, target)
	}
	payload, err := json.Marshal(runpodRequest{
		Input:  task,
		Policy: runpodPolicy{ExecutionTimeout: timeout, TTL: 86_400_000},
	})
	if err != nil {
		return "", err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, url, bytes.NewReader(payload))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+b.token)

	res, err := b.http.Do(req)
	if err != nil {
		return "", fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	defer res.Body.Close()

	// Bounded: the response is a short JSON object, and an endpoint returning
	// something enormous is a reason to stop reading, not to allocate.
	body, err := io.ReadAll(io.LimitReader(res.Body, 64<<10))
	if err != nil {
		return "", fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	if res.StatusCode < 200 || res.StatusCode > 299 {
		// The body often explains it — a bad token, an undeployed stub — and
		// that is worth having in the log.
		return "", fmt.Errorf("%w: %s: %s", ErrUnavailable, res.Status, summarise(body))
	}

	var decoded taskResponse
	if err := json.Unmarshal(body, &decoded); err != nil {
		return "", fmt.Errorf("%w: invalid Runpod response: %v", ErrUnavailable, err)
	}
	if decoded.ID == "" {
		return "", fmt.Errorf("%w: Runpod response contained no job id", ErrUnavailable)
	}
	return decoded.ID, nil
}

// summarise trims an error body to something a log line can carry.
func summarise(body []byte) string {
	text := strings.TrimSpace(string(body))
	const limit = 300
	if len(text) > limit {
		return text[:limit] + "…"
	}
	return text
}
