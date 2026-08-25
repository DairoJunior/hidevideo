package db

import "testing"

// Exact equality made every schema move an outage in both directions, and made
// rollback across a migration impossible. The rule is now "at or ahead of the
// revision this binary was written against", which is what lets the schema move
// first and a binary roll back afterwards.
func TestRevisionAtLeastAdmitsAnAheadSchema(t *testing.T) {
	cases := []struct {
		name     string
		current  string
		expected string
		want     bool
	}{
		{"the revision it was written against", "0011", "0011", true},
		{"one migration ahead, mid-rollout", "0012", "0011", true},
		{"far ahead, after a rollback of the binary", "0020", "0011", true},
		{"behind: the migration has not run yet", "0010", "0011", false},
		{"nothing migrated at all", "", "0011", false},
		// Not orderable, so not guessed about: the fallback is the old rule.
		{"a named revision that happens to match", "abc123", "abc123", true},
		{"a named revision that does not", "abc123", "0011", false},
		{"expected is not a number either", "0011", "head", false},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			if got := revisionAtLeast(testCase.current, testCase.expected); got != testCase.want {
				t.Errorf("revisionAtLeast(%q, %q) = %v, want %v",
					testCase.current, testCase.expected, got, testCase.want)
			}
		})
	}
}

// Zero padding must not be read as an octal or otherwise mishandled: 0011 is
// eleven, and a padded revision has to order against an unpadded one.
func TestRevisionAtLeastIgnoresZeroPadding(t *testing.T) {
	if !revisionAtLeast("0011", "11") {
		t.Error("0011 should be the same revision as 11")
	}
	if revisionAtLeast("0009", "0011") {
		t.Error("0009 is behind 0011")
	}
	if !revisionAtLeast("0100", "0099") {
		t.Error("0100 is ahead of 0099, which string comparison would also get right")
	}
	// The case a lexicographic comparison gets wrong.
	if !revisionAtLeast("100", "99") {
		t.Error("100 is ahead of 99, even though \"100\" sorts before \"99\"")
	}
}
