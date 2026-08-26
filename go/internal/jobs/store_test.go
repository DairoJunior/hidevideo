package jobs

import "testing"

// isLive decides whether a worker callback is applied or dropped as late, so
// a state missing from it strands the job it belongs to.
func TestIsLive(t *testing.T) {
	live := map[string]bool{
		"pending": true,
		// Added in migration 0009. This is what a job becomes the instant it is
		// handed to Beam, and the very next thing that happens is a worker
		// callback — treating it as finished would drop that callback and leave
		// the job sitting at 0% forever.
		"queued":     true,
		"processing": true,

		"completed":   false,
		"failed":      false,
		"interrupted": false,
		"expired":     false,
		"cancelled":   false,
		// An unknown state is not a reason to start writing to a row.
		"":        false,
		"unknown": false,
	}

	for state, want := range live {
		if got := isLive(state); got != want {
			t.Errorf("isLive(%q) = %v, want %v", state, got, want)
		}
	}
}

// Terminal decides whether a progress stream closes, so a terminal state
// missing from it is a screen that waits for an update nobody will send. The
// list has to be the one Python's WebSocket loop breaks on —
// tests/test_terminal_states.py is what compares them, and this is the table
// that says what the answer should be.
func TestTerminal(t *testing.T) {
	terminal := map[string]bool{
		"completed": true,
		"failed":    true,
		// Content screening refused the media. Terminal, and it was missing:
		// the row stops moving and the watcher did not.
		"blocked": true,

		"pending":    false,
		"queued":     false,
		"processing": false,
		// Terminal in the schema, but Python's loop never broke on these and
		// closing early on a state the client does not expect would be a
		// behaviour change rather than a fix.
		"interrupted": false,
		"expired":     false,
		"cancelled":   false,
		"":            false,
		"unknown":     false,
	}

	for state, want := range terminal {
		if got := (Snapshot{State: state}).Terminal(); got != want {
			t.Errorf("Snapshot{State: %q}.Terminal() = %v, want %v", state, got, want)
		}
	}
}

// A blocked job must also stop being written to. isLive is the other half of
// the same decision: Terminal closes the stream, isLive refuses the callback.
func TestBlockedIsNotLive(t *testing.T) {
	if isLive("blocked") {
		t.Error(`isLive("blocked") = true; a refused job must not accept worker callbacks`)
	}
}

// Python appends a job event on a state change or a crossed 10% milestone.
// Matching it is what keeps the event trail the same shape whichever stack
// wrote it.
func TestCrossedMilestone(t *testing.T) {
	cases := []struct {
		previous, current int
		want              bool
	}{
		{0, 0, false},
		{0, 9, false},
		{0, 10, true},
		{10, 19, false},
		{19, 20, true},
		{95, 100, true},
		{100, 100, false},
		// Backwards is still a crossing: it is a visible change either way.
		{50, 40, true},
	}
	for _, tc := range cases {
		if got := crossedMilestone(tc.previous, tc.current); got != tc.want {
			t.Errorf("crossedMilestone(%d, %d) = %v, want %v",
				tc.previous, tc.current, got, tc.want)
		}
	}
}

// progress_percent carries a `between 0 and 100` check constraint, so an
// out-of-range report from a worker has to be clamped rather than rejected —
// failing the write would lose the progress over a rounding error.
func TestClampPercent(t *testing.T) {
	for input, want := range map[int]int{
		-1: 0, 0: 0, 50: 50, 100: 100, 101: 100, 1000: 100,
	} {
		if got := clampPercent(input); got != want {
			t.Errorf("clampPercent(%d) = %d, want %d", input, got, want)
		}
	}
}
