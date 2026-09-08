package ids

import (
	"strings"
	"testing"
)

func TestNewProducesDistinctV4IDs(t *testing.T) {
	seen := make(map[string]bool, 512)
	for range 512 {
		id, err := New()
		if err != nil {
			t.Fatalf("new: %v", err)
		}
		if !IsUUID(id) {
			t.Fatalf("generated an id that does not validate: %q", id)
		}
		// Version and variant nibbles, so an authenticator-visible id is a real
		// v4 rather than 16 arbitrary bytes.
		if id[14] != '4' || !strings.ContainsRune("89ab", rune(id[19])) {
			t.Fatalf("not a version 4 uuid: %q", id)
		}
		if seen[id] {
			t.Fatalf("duplicate id from a random source: %q", id)
		}
		seen[id] = true
	}
}

// A malformed id must be rejected here rather than at the database, where it
// becomes a 500 and an error oracle instead of a 404.
func TestIsUUIDRejectsMalformed(t *testing.T) {
	for _, value := range []string{
		"",
		"not-a-uuid",
		"83da1ef5-5ff0-4a57-a155-9185633ec72",   // one short
		"83da1ef5-5ff0-4a57-a155-9185633ec7222", // one long
		"83da1ef5-5ff0-4a57-a155_9185633ec722",  // wrong separator
		"83da1ef55ff04a57a1559185633ec722",      // unhyphenated
		"83da1ef5-5ff0-4a57-a155-9185633ec72z",  // not hex
		"83da1ef5-5ff0-4a57-a155-9185633ec722 ", // trailing space
	} {
		if IsUUID(value) {
			t.Errorf("accepted %q", value)
		}
	}
	if !IsUUID("83da1ef5-5ff0-4a57-a155-9185633ec722") {
		t.Error("rejected a well-formed uuid")
	}
	// Postgres and Python both accept uppercase hex.
	if !IsUUID("83DA1EF5-5FF0-4A57-A155-9185633EC722") {
		t.Error("rejected an uppercase uuid")
	}
}
