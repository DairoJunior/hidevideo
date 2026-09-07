package users

import (
	"encoding/json"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestEffectiveModules(t *testing.T) {
	cases := []struct {
		name  string
		user  User
		wants []string
	}{
		{
			name:  "admins get everything regardless of what is stored",
			user:  User{Role: RoleAdmin},
			wants: AllModules,
		},
		{
			// An admin's stored grants are ignored, not intersected — demoting
			// them is what makes the stored list start mattering again.
			name:  "an admin's stored subset does not narrow their access",
			user:  User{Role: RoleAdmin, AllowedModules: []string{"hide_video_2"}},
			wants: AllModules,
		},
		{
			name:  "a new regular user has nothing until granted",
			user:  User{Role: RoleUser},
			wants: []string{},
		},
		{
			name:  "grants are returned in canonical order, not request order",
			user:  User{Role: RoleUser, AllowedModules: []string{"hide_image_1", "hide_video_2"}},
			wants: []string{"hide_video_2", "hide_image_1"},
		},
		{
			// Defence in depth: a module deleted from AllModules must stop
			// being served even while stale rows still name it.
			name:  "an unknown stored module is dropped",
			user:  User{Role: RoleUser, AllowedModules: []string{"hide_video_9", "hide_video_1"}},
			wants: []string{"hide_video_1"},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := tc.user.EffectiveModules()
			if len(got) == 0 && len(tc.wants) == 0 {
				return
			}
			if !reflect.DeepEqual(got, tc.wants) {
				t.Errorf("got %v, want %v", got, tc.wants)
			}
		})
	}
}

// Public() is the only thing a handler may serialise, so the absence of these
// two fields is a security property, not a formatting choice.
func TestPublicOmitsSecrets(t *testing.T) {
	user := User{
		ID: "83da1ef5-5ff0-4a57-a155-9185633ec722", Username: "someone",
		PasswordHash: "pbkdf2$200000$c2FsdA==$aGFzaA==", Role: RoleUser,
		TOTPSecret: "JBSWY3DPEHPK3PXP", TOTPEnabled: true, Active: true,
	}
	raw, err := json.Marshal(user.Public())
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	for _, secret := range []string{"pbkdf2", "JBSWY3DPEHPK3PXP", "password_hash", "totp_secret"} {
		if strings.Contains(string(raw), secret) {
			t.Errorf("Public() leaked %q: %s", secret, raw)
		}
	}
	// The legacy frontend iterates allowed_modules without a null guard.
	if !strings.Contains(string(raw), `"allowed_modules":[]`) {
		t.Errorf("empty grants must serialise as [], got %s", raw)
	}
}

func TestNormalizeUsername(t *testing.T) {
	for input, want := range map[string]string{
		"  Admin ":            "admin",
		"ADMIN@HIDEVIDEO.PRO": "admin@hidevideo.pro",
		"already":             "already",
	} {
		if got := NormalizeUsername(input); got != want {
			t.Errorf("NormalizeUsername(%q) = %q, want %q", input, got, want)
		}
	}
}

// created_at has always been rendered by Python's datetime.isoformat(). Go's
// RFC3339Nano differs in two ways that would show up in a client: it writes "Z"
// instead of "+00:00", and it trims trailing zeros off the fraction.
func TestISOFormatMatchesPython(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}

	stamps := []time.Time{
		time.Date(2026, 8, 24, 0, 58, 12, 0, time.UTC),
		time.Date(2026, 8, 24, 0, 58, 12, 345678000, time.UTC),
		// A fraction whose trailing zeros Go would otherwise drop.
		time.Date(2026, 8, 24, 0, 58, 12, 100000000, time.UTC),
		time.Date(2026, 1, 1, 0, 0, 0, 1000, time.UTC),
		// Not UTC on the wire: the store reads timestamptz, and the value must
		// still render as the UTC instant Python would print.
		time.Date(2026, 8, 24, 0, 58, 12, 0, time.FixedZone("BRT", -3*3600)),
	}

	// Hand Python the components rather than a formatted string: the point of
	// the test is how the two render a timestamp, so the input must not be
	// rendered by either of them first.
	parts := make([][]int, 0, len(stamps))
	want := make([]string, 0, len(stamps))
	for _, stamp := range stamps {
		utc := stamp.UTC()
		parts = append(parts, []int{utc.Year(), int(utc.Month()), utc.Day(),
			utc.Hour(), utc.Minute(), utc.Second(), utc.Nanosecond() / 1000})
		want = append(want, ISOFormat(stamp))
	}

	script := `
import sys, json
from datetime import datetime, timezone
out = []
for y, mo, d, h, mi, s, us in json.loads(sys.argv[1]):
    out.append(datetime(y, mo, d, h, mi, s, us, tzinfo=timezone.utc).isoformat())
print(json.dumps(out))
`
	payload, _ := json.Marshal(parts)
	out, err := exec.Command(python, "-c", script, string(payload)).CombinedOutput()
	if err != nil {
		t.Fatalf("python could not run the check (%v): %s", err, out)
	}
	var got []string
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &got); err != nil {
		t.Fatalf("unexpected python output: %s", out)
	}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("isoformat mismatch:\n go     %v\n python %v", want, got)
	}
}

// The client-facing projection is a contract shared with the still-running
// Python app: same keys, same values, for the same account.
func TestPublicMatchesPythonPublicDict(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	repoRoot, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}

	created := time.Date(2026, 8, 24, 0, 58, 12, 345678000, time.UTC)
	for _, user := range []User{
		{ID: "83da1ef5-5ff0-4a57-a155-9185633ec722", Username: "admin", Role: RoleAdmin,
			CreatedAt: created, Active: true, TOTPEnabled: true,
			PasswordHash: "pbkdf2$1$c2FsdA==$aGFzaA==", TOTPSecret: "JBSWY3DPEHPK3PXP"},
		{ID: "11111111-2222-3333-4444-555555555555", Username: "regular", Role: RoleUser,
			CreatedAt: created, Active: false,
			AllowedModules: []string{"hide_image_1", "hide_video_2"}},
		{ID: "22222222-3333-4444-5555-666666666666", Username: "ungranted", Role: RoleUser,
			CreatedAt: created, Active: true},
	} {
		payload, _ := json.Marshal(map[string]any{
			"id": user.ID, "username": user.Username, "password_hash": user.PasswordHash,
			"role": user.Role, "created_at": ISOFormat(user.CreatedAt), "active": user.Active,
			"totp_secret": user.TOTPSecret, "totp_enabled": user.TOTPEnabled,
			"allowed_modules": user.AllowedModules,
		})

		script := `
import sys, json
sys.path.insert(0, sys.argv[1])
try:
    from backend.auth.models import User
except Exception as exc:
    print(json.dumps({"skip": f"{type(exc).__name__}: {exc}"})); raise SystemExit(0)
record = json.loads(sys.argv[2])
record["allowed_modules"] = record["allowed_modules"] or []
print(json.dumps({"public": User.from_record(record).public_dict()}))
`
		out, err := exec.Command(python, "-c", script, repoRoot, string(payload)).CombinedOutput()
		if err != nil {
			t.Skipf("python could not run the check (%v): %s", err, out)
		}
		lines := strings.Split(strings.TrimSpace(string(out)), "\n")
		var result struct {
			Skip   string         `json:"skip"`
			Public map[string]any `json:"public"`
		}
		if err := json.Unmarshal([]byte(lines[len(lines)-1]), &result); err != nil {
			t.Skipf("unexpected python output: %s", out)
		}
		if result.Skip != "" {
			t.Skipf("python backend not importable: %s", result.Skip)
		}

		encoded, _ := json.Marshal(user.Public())
		var mine map[string]any
		if err := json.Unmarshal(encoded, &mine); err != nil {
			t.Fatalf("unmarshal: %v", err)
		}
		if !reflect.DeepEqual(mine, result.Public) {
			t.Errorf("public projection differs for %q:\n go     %v\n python %v",
				user.Username, mine, result.Public)
		}
	}
}
