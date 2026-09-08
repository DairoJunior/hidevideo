package progress

import (
	"sync"
	"testing"
)

func TestPublishWakesSubscribers(t *testing.T) {
	broker := New()
	first, releaseFirst := broker.Subscribe("job-1")
	second, releaseSecond := broker.Subscribe("job-1")
	other, releaseOther := broker.Subscribe("job-2")
	defer releaseFirst()
	defer releaseSecond()
	defer releaseOther()

	broker.Publish(Signal{JobID: "job-1"})

	for name, ch := range map[string]<-chan struct{}{"first": first, "second": second} {
		select {
		case <-ch:
		default:
			t.Errorf("%s subscriber was not woken", name)
		}
	}
	// A signal must not leak across jobs: one user's stream would otherwise
	// re-read on every other user's progress.
	select {
	case <-other:
		t.Error("a subscriber to a different job was woken")
	default:
	}
}

// The callback that records job state must never be slowed down by a client
// that has stopped reading.
func TestPublishNeverBlocksOnASlowSubscriber(t *testing.T) {
	broker := New()
	updates, release := broker.Subscribe("job-1")
	defer release()

	for range 1000 {
		broker.Publish(Signal{JobID: "job-1"})
	}

	// Coalesced to a single pending wake-up, which is all a "look again"
	// signal needs to convey.
	if len(updates) != 1 {
		t.Errorf("pending signals: got %d, want 1", len(updates))
	}
}

func TestReleaseStopsDelivery(t *testing.T) {
	broker := New()
	updates, release := broker.Subscribe("job-1")

	release()
	broker.Publish(Signal{JobID: "job-1"})

	select {
	case <-updates:
		t.Error("a released subscriber still received a signal")
	default:
	}
	if got := broker.Subscribers("job-1"); got != 0 {
		t.Errorf("subscribers after release: got %d, want 0", got)
	}
}

// Releasing twice happens naturally when a handler defers the release and also
// returns through an error path that released early.
func TestReleaseIsIdempotent(t *testing.T) {
	broker := New()
	_, release := broker.Subscribe("job-1")
	release()
	release()
	if got := broker.Subscribers("job-1"); got != 0 {
		t.Errorf("subscribers: got %d, want 0", got)
	}
}

// Publish runs on the callback path while subscribers come and go on request
// goroutines; the race detector is the point of this test.
func TestConcurrentUse(t *testing.T) {
	broker := New()
	var wg sync.WaitGroup

	for i := range 16 {
		wg.Add(2)
		go func() {
			defer wg.Done()
			updates, release := broker.Subscribe("job-1")
			defer release()
			<-updates
		}()
		go func() {
			defer wg.Done()
			for range 32 {
				broker.Publish(Signal{JobID: "job-1"})
			}
			_ = i
		}()
	}

	// Keep publishing until every waiting subscriber has been woken.
	done := make(chan struct{})
	go func() {
		wg.Wait()
		close(done)
	}()
	for {
		select {
		case <-done:
			if got := broker.Subscribers("job-1"); got != 0 {
				t.Errorf("subscribers left behind: %d", got)
			}
			return
		default:
			broker.Publish(Signal{JobID: "job-1"})
		}
	}
}
