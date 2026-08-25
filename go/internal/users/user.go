// Package users owns accounts and their module permissions.
//
// The domain model mirrors backend/auth/models.py::User and the store mirrors
// backend/auth/postgres_user_repository.py. Both stacks read and write the same
// rows during the strangler cutover, so the rules that decide what a user may
// do — and what is safe to send back to them — have to agree exactly.
package users

import (
	"fmt"
	"strings"
	"time"
)

// Roles. The database enforces these too (ck_users_role), but rejecting an
// unknown role before the insert gives a 422 instead of a 500.
const (
	RoleAdmin = "admin"
	RoleUser  = "user"
)

// AllModules is the canonical module list *in canonical order*. Permission
// sets are always re-derived through this slice rather than echoed back in
// whatever order they arrived, which is what keeps the API's output stable.
var AllModules = []string{
	"hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
	"hide_video_5",
	"hide_image_1", "hide_image_2",
}

// ValidRole reports whether a role may be stored.
func ValidRole(role string) bool { return role == RoleAdmin || role == RoleUser }

// KnownModule reports whether a module id exists.
func KnownModule(id string) bool {
	for _, module := range AllModules {
		if module == id {
			return true
		}
	}
	return false
}

// User is an account. TOTPSecret is the decrypted base32 secret and must never
// leave the process — Public() is the only thing handlers may serialise.
type User struct {
	ID             string
	Username       string
	PasswordHash   string
	Role           string
	CreatedAt      time.Time
	Active         bool
	TOTPSecret     string
	TOTPEnabled    bool
	AllowedModules []string
}

func (u User) IsAdmin() bool { return u.Role == RoleAdmin }

// EffectiveModules is what the user may actually use. Admins always get the
// full set regardless of what is stored for them, matching Python; a regular
// user gets only what was granted, in canonical order.
func (u User) EffectiveModules() []string {
	if u.IsAdmin() {
		out := make([]string, len(AllModules))
		copy(out, AllModules)
		return out
	}
	granted := make(map[string]bool, len(u.AllowedModules))
	for _, module := range u.AllowedModules {
		granted[module] = true
	}
	out := make([]string, 0, len(u.AllowedModules))
	for _, module := range AllModules {
		if granted[module] {
			out = append(out, module)
		}
	}
	return out
}

// Public is the client-facing projection: User.public_dict() in Python, with
// the password hash and the TOTP secret removed and the module list reported
// as the *effective* one so an admin's UI renders correctly even though their
// stored grant list is empty.
//
// Field order matches Python's dataclass order, and AllowedModules is
// non-nil-initialised so an empty grant serialises as [] rather than null —
// the legacy frontend iterates it without a guard.
type Public struct {
	ID             string   `json:"id"`
	Username       string   `json:"username"`
	Role           string   `json:"role"`
	CreatedAt      string   `json:"created_at"`
	Active         bool     `json:"active"`
	TOTPEnabled    bool     `json:"totp_enabled"`
	AllowedModules []string `json:"allowed_modules"`
}

func (u User) Public() Public {
	modules := u.EffectiveModules()
	if modules == nil {
		modules = []string{}
	}
	return Public{
		ID:             u.ID,
		Username:       u.Username,
		Role:           u.Role,
		CreatedAt:      ISOFormat(u.CreatedAt),
		Active:         u.Active,
		TOTPEnabled:    u.TOTPEnabled,
		AllowedModules: modules,
	}
}

// NormalizeUsername is the uniqueness key: users.normalized_username. Kept in
// one place because a mismatch would let two accounts share a name on one stack
// and collide on the other.
func NormalizeUsername(username string) string {
	return strings.ToLower(strings.TrimSpace(username))
}

// ISOFormat renders a timestamp the way Python's datetime.isoformat() does,
// because that string is what the Python app has always put in created_at and
// clients may well be parsing or comparing it.
//
// The differences from Go's RFC3339Nano are real: Python omits the fractional
// part entirely when it is zero and otherwise always prints six digits (Go
// trims trailing zeros), and it writes a numeric "+00:00" offset rather than
// "Z".
func ISOFormat(t time.Time) string {
	if t.IsZero() {
		return ""
	}
	t = t.UTC()
	out := t.Format("2006-01-02T15:04:05")
	if micros := t.Nanosecond() / 1000; micros != 0 {
		out += fmt.Sprintf(".%06d", micros)
	}
	return out + "+00:00"
}
