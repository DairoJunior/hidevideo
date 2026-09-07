// Package progress fans job updates out to connected clients.
//
// This replaces the half-second database poll the FastAPI WebSocket ran per
// connected client. Workers report over HTTP (see internal/httpapi's
// /internal/jobs/* callbacks), the callback publishes here, and every stream
// watching that job wakes immediately instead of on its next tick.
//
// In-process on purpose: a single always-on Fly instance serves the whole
// product at this scale, and the alternative — Postgres LISTEN/NOTIFY or a
// Redis channel — is a moving part to run and pay for. When a second instance
// is needed, this interface is the seam to put one behind: the streams already
// re-read the row, so a cross-instance signal only has to say "look again".
package progress

import "sync"

// Signal says a job changed. It carries no state deliberately.
//
// The streams re-read the job row when woken, so there is exactly one source of
// truth for what a client is told. A payload here would be a second one, and it
// would be the one that goes stale — the FastAPI app still writes jobs it runs
// in-process without ever passing through this package.
type Signal struct {
	JobID string
}

// Broker routes signals to subscribers.
type Broker struct {
	mu     sync.Mutex
	next   uint64
	byJob  map[string]map[uint64]chan struct{}
	closed bool
}

func New() *Broker {
	return &Broker{byJob: make(map[string]map[uint64]chan struct{})}
}

// Subscribe returns a channel that receives a value whenever the job changes,
// and a function that must be called to release it.
//
// The channel has a one-slot buffer and Publish never blocks on it: a signal
// carries no information beyond "look again", so one already waiting is as good
// as two. That is what stops a stalled client — a browser tab on a dead
// connection — from backing up the worker callback that is trying to record job
// state.
func (b *Broker) Subscribe(jobID string) (<-chan struct{}, func()) {
	b.mu.Lock()
	defer b.mu.Unlock()

	updates := make(chan struct{}, 1)
	if b.closed {
		close(updates)
		return updates, func() {}
	}

	id := b.next
	b.next++
	if b.byJob[jobID] == nil {
		b.byJob[jobID] = make(map[uint64]chan struct{})
	}
	b.byJob[jobID][id] = updates

	var once sync.Once
	return updates, func() {
		once.Do(func() {
			b.mu.Lock()
			defer b.mu.Unlock()
			if subscribers := b.byJob[jobID]; subscribers != nil {
				delete(subscribers, id)
				// Drop the empty map so a long-running server does not
				// accumulate one entry per job it has ever streamed.
				if len(subscribers) == 0 {
					delete(b.byJob, jobID)
				}
			}
		})
	}
}

// Publish wakes everyone watching the job. Safe to call from a request handler:
// it holds the lock only long enough to do a non-blocking send per subscriber.
func (b *Broker) Publish(signal Signal) {
	b.mu.Lock()
	defer b.mu.Unlock()

	for _, updates := range b.byJob[signal.JobID] {
		select {
		case updates <- struct{}{}:
		default:
			// Already pending; nothing to add.
		}
	}
}

// Subscribers reports how many streams are watching a job. Exported for tests
// and for a future admin view of live connections.
func (b *Broker) Subscribers(jobID string) int {
	b.mu.Lock()
	defer b.mu.Unlock()
	return len(b.byJob[jobID])
}
