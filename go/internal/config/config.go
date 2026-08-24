// Package config loads and validates the control plane's environment.
//
// It carries over two fail-closed guards from the Python app, because both
// protect against mistakes that are cheap to make and expensive to discover
// in production:
//
//   - Local isolation (engine/environment_policy.py): when
//     HIDEVIDEO_ENVIRONMENT=local, refuse to start if anything points at a
//     non-local resource, so a stray production DSN or R2 bucket in .env.local
//     cannot quietly reach real user data.
//   - TLS enforcement (backend/persistence/settings.py): a remote database URL
//     must use sslmode=verify-full and supply a root certificate.
package config

import (
	"errors"
	"fmt"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

// Hosts the local-isolation guard accepts. Mirrors _LOCAL_HOSTS and
// _LOCAL_OBJECT_HOSTS; the extra names are the Docker Compose service
// hostnames used by compose.local.yml.
var (
	localHosts       = set("localhost", "127.0.0.1", "::1", "db", "local-db")
	localObjectHosts = set("localhost", "127.0.0.1", "::1", "object-store", "local-object-store")

	// Feature flags that must be off in a local environment.
	disabledLocalFlags = []string{
		"HIDEVIDEO_DISTRIBUTED_WORKERS",
		"HIDEVIDEO_DIRECT_R2_UPLOAD",
		"HIDEVIDEO_DESKTOP_PAIRING",
	}
)

// ExpectedRevision is the Alembic revision this build is written against.
// /health/ready reports not-ready when the database is on a different one, so
// a rollout cannot silently serve traffic against a schema it disagrees with.
// Kept in lockstep with backend/persistence/database.py's expected_revision.
const ExpectedRevision = "0009"

// Config is the validated environment. Secrets are held as values here and
// never logged; String() is deliberately not implemented to avoid accidental
// interpolation into a log line.
type Config struct {
	Environment  string
	Addr         string
	DatabaseURL  string
	AuthSecret   []byte
	CookieName   string
	CookieSecure bool

	// Session lifetime. Both stacks mint tokens against the same secret, so
	// this has to track AUTH_TOKEN_TTL or a cookie issued by one would outlive
	// what the other considers a session.
	TokenTTL time.Duration

	// Fernet key protecting users.totp_secret_encrypted. Optional: a
	// deployment with no 2FA enrolled has no secrets to open. When a row does
	// carry one and this is unset, the read fails closed rather than logging
	// the user in without their second factor.
	TOTPEncryptionKey string

	// Shared secret the Beam workers present on /internal/* callbacks. They
	// hold no database credentials, so this is the only thing standing between
	// an unauthenticated caller and a job-state write.
	InternalToken string

	// Label recorded on job_results.storage_backend. The worker does not know
	// which bucket this deployment points at, so the control plane supplies it.
	// Mirrors engine/config.py::get_object_storage_backend.
	ObjectStorageBackend string
}

// IsolationError marks a refusal by the local-isolation guard, so the caller
// can tell "misconfigured" apart from "genuinely broken".
type IsolationError struct{ Variable string }

func (e *IsolationError) Error() string {
	return fmt.Sprintf("local environment isolation rejected variable %s", e.Variable)
}

// Load reads configuration from the process environment and validates it.
func Load() (Config, error) {
	return load(os.LookupEnv)
}

// load takes its lookup function so tests can supply an environment without
// mutating the process.
func load(lookup func(string) (string, bool)) (Config, error) {
	get := func(name string) string {
		v, _ := lookup(name)
		return strings.TrimSpace(v)
	}

	cfg := Config{
		Environment:          strings.ToLower(get("HIDEVIDEO_ENVIRONMENT")),
		Addr:                 firstNonEmpty(get("HIDEVIDEO_API_ADDR"), ":8080"),
		DatabaseURL:          get("DATABASE_URL"),
		AuthSecret:           []byte(get("AUTH_SECRET_KEY")),
		CookieName:           firstNonEmpty(get("AUTH_COOKIE_NAME"), "adv_session"),
		CookieSecure:         get("AUTH_COOKIE_SECURE") == "1",
		TOTPEncryptionKey:    get("TOTP_ENCRYPTION_KEY"),
		InternalToken:        get("HIDEVIDEO_INTERNAL_API_TOKEN"),
		ObjectStorageBackend: firstNonEmpty(strings.ToLower(get("OBJECT_STORAGE_BACKEND")), "r2"),
	}

	ttl, err := tokenTTL(get("AUTH_TOKEN_TTL"))
	if err != nil {
		return Config{}, err
	}
	cfg.TokenTTL = ttl

	if err := ValidateIsolation(get); err != nil {
		return Config{}, err
	}

	if cfg.DatabaseURL == "" {
		return Config{}, errors.New("config: DATABASE_URL is required")
	}
	if len(cfg.AuthSecret) == 0 {
		// Python can generate and persist a secret on first run; a server does
		// not get to invent one, because a fresh secret invalidates every
		// existing session.
		return Config{}, errors.New("config: AUTH_SECRET_KEY is required")
	}
	switch cfg.ObjectStorageBackend {
	case "disk", "s3-local", "r2":
	default:
		// engine/config.py raises on an unrecognised value rather than
		// defaulting, so a typo cannot silently mislabel stored artifacts.
		return Config{}, errors.New("config: OBJECT_STORAGE_BACKEND must be disk, s3-local or r2")
	}
	if err := requireVerifiedTLS(cfg.DatabaseURL, cfg.Environment, get); err != nil {
		return Config{}, err
	}
	cfg.DatabaseURL = NormalizeDatabaseURL(cfg.DatabaseURL)
	return cfg, nil
}

// defaultTokenTTL matches backend/auth/settings.py's twelve hours.
const defaultTokenTTL = 12 * time.Hour

// tokenTTL parses AUTH_TOKEN_TTL, which Python reads as a plain number of
// seconds. A malformed value is fatal rather than silently falling back: an
// operator who typed "12h" meant to change the lifetime, and quietly serving
// the default would hide that.
func tokenTTL(raw string) (time.Duration, error) {
	if raw == "" {
		return defaultTokenTTL, nil
	}
	seconds, err := strconv.Atoi(raw)
	if err != nil || seconds <= 0 {
		return 0, errors.New("config: AUTH_TOKEN_TTL must be a positive number of seconds")
	}
	return time.Duration(seconds) * time.Second, nil
}

// NormalizeDatabaseURL strips SQLAlchemy's driver suffix from the scheme.
//
// Both stacks read the same DATABASE_URL during the cutover, but they disagree
// about its form: SQLAlchemy wants an explicit driver
// (postgresql+psycopg://...), while pgx parses that as a keyword/value string
// and fails outright. Rather than make operators maintain two variables that
// must never drift apart, accept Python's form and reduce it to what pgx
// understands.
func NormalizeDatabaseURL(raw string) string {
	scheme, rest, found := strings.Cut(raw, "://")
	if !found {
		return raw
	}
	if base, _, hasDriver := strings.Cut(scheme, "+"); hasDriver {
		return base + "://" + rest
	}
	return raw
}

// ValidateIsolation ports engine/environment_policy.py::validate_environment.
// It is a no-op unless HIDEVIDEO_ENVIRONMENT is exactly "local".
func ValidateIsolation(get func(string) string) error {
	if !strings.EqualFold(get("HIDEVIDEO_ENVIRONMENT"), "local") {
		return nil
	}

	if err := requireLocalURL("DATABASE_URL", get("DATABASE_URL"), localHosts); err != nil {
		return err
	}
	// Python falls back to DATABASE_URL when MIGRATION_DATABASE_URL is unset.
	migrationURL := get("MIGRATION_DATABASE_URL")
	if migrationURL == "" {
		migrationURL = get("DATABASE_URL")
	}
	if err := requireLocalURL("MIGRATION_DATABASE_URL", migrationURL, localHosts); err != nil {
		return err
	}
	if err := requireLocalURL("R2_ENDPOINT_URL", get("R2_ENDPOINT_URL"), localObjectHosts); err != nil {
		return err
	}
	if err := requireLocalURL("PUBLIC_BASE_URL", get("PUBLIC_BASE_URL"), localHosts); err != nil {
		return err
	}

	origins := splitList(get("ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"))
	if len(origins) == 0 {
		return &IsolationError{"ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"}
	}
	for _, origin := range origins {
		if !localHosts[hostname(origin)] {
			return &IsolationError{"ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"}
		}
	}

	hosts := splitList(get("ADVERSARIAL_VIDEO_ALLOWED_HOSTS"))
	if len(hosts) == 0 {
		return &IsolationError{"ADVERSARIAL_VIDEO_ALLOWED_HOSTS"}
	}
	for _, h := range hosts {
		// These are bare hostnames, not URLs.
		if !localHosts[strings.ToLower(h)] {
			return &IsolationError{"ADVERSARIAL_VIDEO_ALLOWED_HOSTS"}
		}
	}

	if get("R2_BUCKET") != "hidevideo-local" {
		return &IsolationError{"R2_BUCKET"}
	}
	if get("AUTH_COOKIE_SECURE") != "0" {
		return &IsolationError{"AUTH_COOKIE_SECURE"}
	}
	for _, flag := range disabledLocalFlags {
		if get(flag) != "0" {
			return &IsolationError{flag}
		}
	}
	return nil
}

// requireVerifiedTLS ports backend/persistence/settings.py::_require_verified_tls.
func requireVerifiedTLS(databaseURL, environment string, get func(string) string) error {
	host := hostname(databaseURL)
	trustedLocal := set("", "localhost", "127.0.0.1", "::1", "db")
	if trustedLocal[host] || (environment == "local" && host == "local-db") {
		return nil
	}

	parsed, err := url.Parse(databaseURL)
	if err != nil {
		return fmt.Errorf("config: DATABASE_URL is not a valid URL: %w", err)
	}
	sslmode := parsed.Query().Get("sslmode")
	if sslmode == "" {
		sslmode = get("PGSSLMODE")
	}
	if sslmode != "verify-full" {
		return errors.New("config: remote DATABASE_URL requires sslmode=verify-full")
	}
	if get("PGSSLROOTCERT") == "" {
		return errors.New("config: remote DATABASE_URL requires PGSSLROOTCERT")
	}
	return nil
}

func requireLocalURL(name, value string, allowed map[string]bool) error {
	if value == "" || !allowed[hostname(value)] {
		return &IsolationError{name}
	}
	return nil
}

// hostname mirrors the Python helper: return the URL's host lowercased, or ""
// when the value does not parse as a URL with a host.
func hostname(value string) string {
	if value == "" {
		return ""
	}
	parsed, err := url.Parse(value)
	if err != nil {
		return ""
	}
	return strings.ToLower(parsed.Hostname())
}

func splitList(value string) []string {
	var out []string
	for _, item := range strings.Split(value, ",") {
		if trimmed := strings.TrimSpace(item); trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}

func firstNonEmpty(values ...string) string {
	for _, v := range values {
		if v != "" {
			return v
		}
	}
	return ""
}

func set(items ...string) map[string]bool {
	out := make(map[string]bool, len(items))
	for _, item := range items {
		out[item] = true
	}
	return out
}
