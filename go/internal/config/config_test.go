package config

import (
	"errors"
	"os"
	"regexp"
	"strings"
	"testing"
	"time"
)

// localEnv is a complete, valid local environment. Tests mutate one key at a
// time from this baseline so a failure names exactly which guard fired.
func localEnv() map[string]string {
	return map[string]string{
		"HIDEVIDEO_ENVIRONMENT":             "local",
		"DATABASE_URL":                      "postgresql://u:p@local-db:5432/hidevideo_local",
		"MIGRATION_DATABASE_URL":            "postgresql://u:p@local-db:5432/hidevideo_local",
		"R2_ENDPOINT_URL":                   "http://local-object-store:9000",
		"R2_BUCKET":                         "hidevideo-local",
		"PUBLIC_BASE_URL":                   "http://127.0.0.1:8000",
		"ADVERSARIAL_VIDEO_ALLOWED_ORIGINS": "http://127.0.0.1:8000,http://localhost:8000",
		"ADVERSARIAL_VIDEO_ALLOWED_HOSTS":   "127.0.0.1,localhost",
		"AUTH_COOKIE_SECURE":                "0",
		"HIDEVIDEO_DISTRIBUTED_WORKERS":     "0",
		"HIDEVIDEO_DIRECT_R2_UPLOAD":        "0",
		"HIDEVIDEO_DESKTOP_PAIRING":         "0",
		"AUTH_SECRET_KEY":                   "local-secret",
		"HIDEVIDEO_INTERNAL_API_TOKEN":      "local-internal-token",
	}
}

func getter(env map[string]string) func(string) string {
	return func(name string) string { return strings.TrimSpace(env[name]) }
}

func lookup(env map[string]string) func(string) (string, bool) {
	return func(name string) (string, bool) {
		v, ok := env[name]
		return v, ok
	}
}

func TestLocalEnvironmentIsAccepted(t *testing.T) {
	if err := ValidateIsolation(getter(localEnv())); err != nil {
		t.Fatalf("a valid local environment was rejected: %v", err)
	}
}

// The guard only applies to an explicitly local environment; production must
// not be constrained to loopback hosts.
func TestIsolationIsSkippedOutsideLocal(t *testing.T) {
	for _, environment := range []string{"", "production", "staging"} {
		env := map[string]string{
			"HIDEVIDEO_ENVIRONMENT": environment,
			"DATABASE_URL":          "postgresql://u:p@db.example.com:5432/app",
		}
		if err := ValidateIsolation(getter(env)); err != nil {
			t.Errorf("environment %q should skip the guard, got %v", environment, err)
		}
	}
}

// Each of these is a way a production resource could leak into a local run.
// They must all be refused, and the error must name the offending variable so
// the operator knows what to fix.
func TestIsolationRejectsNonLocalResources(t *testing.T) {
	cases := []struct {
		name     string
		key      string
		value    string
		expected string
	}{
		{"production database", "DATABASE_URL",
			"postgresql://u:p@db.prod.supabase.co:5432/postgres", "DATABASE_URL"},
		{"production migration database", "MIGRATION_DATABASE_URL",
			"postgresql://u:p@db.prod.supabase.co:5432/postgres", "MIGRATION_DATABASE_URL"},
		{"real R2 endpoint", "R2_ENDPOINT_URL",
			"https://abc123.r2.cloudflarestorage.com", "R2_ENDPOINT_URL"},
		// This one ends up inside a signed URL handed to a browser, so a local
		// run must not be able to point it at production.
		{"real R2 public endpoint", "R2_PUBLIC_ENDPOINT_URL",
			"https://abc123.r2.cloudflarestorage.com", "R2_PUBLIC_ENDPOINT_URL"},
		{"production bucket", "R2_BUCKET", "hidevideo-prod", "R2_BUCKET"},
		{"public base url", "PUBLIC_BASE_URL", "https://hidevideo.pro", "PUBLIC_BASE_URL"},
		{"remote origin", "ADVERSARIAL_VIDEO_ALLOWED_ORIGINS",
			"https://hidevideo.pro", "ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"},
		{"remote host", "ADVERSARIAL_VIDEO_ALLOWED_HOSTS",
			"hidevideo.pro", "ADVERSARIAL_VIDEO_ALLOWED_HOSTS"},
		{"secure cookie", "AUTH_COOKIE_SECURE", "1", "AUTH_COOKIE_SECURE"},
		{"distributed workers on", "HIDEVIDEO_DISTRIBUTED_WORKERS", "1",
			"HIDEVIDEO_DISTRIBUTED_WORKERS"},
		{"direct R2 upload on", "HIDEVIDEO_DIRECT_R2_UPLOAD", "1",
			"HIDEVIDEO_DIRECT_R2_UPLOAD"},
		{"desktop pairing on", "HIDEVIDEO_DESKTOP_PAIRING", "1",
			"HIDEVIDEO_DESKTOP_PAIRING"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			env := localEnv()
			env[tc.key] = tc.value

			err := ValidateIsolation(getter(env))
			if err == nil {
				t.Fatalf("%s=%q was accepted in a local environment", tc.key, tc.value)
			}
			var isolationErr *IsolationError
			if !errors.As(err, &isolationErr) {
				t.Fatalf("expected an IsolationError, got %T: %v", err, err)
			}
			if isolationErr.Variable != tc.expected {
				t.Errorf("blamed %q, expected %q", isolationErr.Variable, tc.expected)
			}
		})
	}
}

// A missing value is as dangerous as a wrong one: an empty allowlist would
// otherwise pass a "no bad entries" check trivially.
func TestIsolationRejectsEmptyAllowlists(t *testing.T) {
	for _, key := range []string{
		"ADVERSARIAL_VIDEO_ALLOWED_ORIGINS",
		"ADVERSARIAL_VIDEO_ALLOWED_HOSTS",
		"DATABASE_URL",
		"R2_ENDPOINT_URL",
		"PUBLIC_BASE_URL",
	} {
		env := localEnv()
		env[key] = ""
		if err := ValidateIsolation(getter(env)); err == nil {
			t.Errorf("empty %s was accepted", key)
		}
	}
}

// One bad entry in an otherwise-local list must still fail.
func TestIsolationRejectsMixedOriginList(t *testing.T) {
	env := localEnv()
	env["ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"] = "http://127.0.0.1:8000,https://hidevideo.pro"
	if err := ValidateIsolation(getter(env)); err == nil {
		t.Error("a list mixing local and remote origins was accepted")
	}
}

// MIGRATION_DATABASE_URL falls back to DATABASE_URL, matching Python.
func TestMigrationURLFallsBackToDatabaseURL(t *testing.T) {
	env := localEnv()
	delete(env, "MIGRATION_DATABASE_URL")
	if err := ValidateIsolation(getter(env)); err != nil {
		t.Errorf("unset MIGRATION_DATABASE_URL should fall back: %v", err)
	}

	env = localEnv()
	delete(env, "MIGRATION_DATABASE_URL")
	env["DATABASE_URL"] = "postgresql://u:p@db.prod.example.com:5432/postgres"
	if err := ValidateIsolation(getter(env)); err == nil {
		t.Error("fallback to a remote DATABASE_URL should be rejected")
	}
}

func TestLoadRequiresSecretsAndDatabase(t *testing.T) {
	env := localEnv()
	delete(env, "AUTH_SECRET_KEY")
	if _, err := load(lookup(env)); err == nil {
		t.Error("missing AUTH_SECRET_KEY was accepted; a generated one would " +
			"invalidate every existing session")
	}
}

func TestLoadDefaults(t *testing.T) {
	cfg, err := load(lookup(localEnv()))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.CookieName != "adv_session" {
		t.Errorf("cookie name: got %q, want the Python default adv_session", cfg.CookieName)
	}
	if cfg.Addr == "" {
		t.Error("addr should have a default")
	}
	if cfg.CookieSecure {
		t.Error("AUTH_COOKIE_SECURE=0 should not yield a secure cookie")
	}
}

// Every reconciler timeout has to be non-zero, and this is a regression test
// rather than a tidiness one.
//
// `HIDEVIDEO_RECONCILE_VALIDATION_SEC` was read out of a map that nothing ever
// wrote it into, so `ValidationTimeout` was the missing-key zero. The sweep's
// cutoff is `now.Add(-ValidationTimeout)`, which at zero matches every upload
// awaiting a verdict — including one whose worker is still probing it — so up
// to `Batch` of them were re-dispatched to the validation queue on every
// 60-second pass, forever, on a platform billed by the second. Nothing logged
// anything, and setting the variable could not work around it.
//
// Checked as a family, not as one field: the defect was a name missing from a
// list, and asserting only the name that went missing last time would not
// catch the next one.
func TestEveryReconcilerTimeoutHasANonZeroDefault(t *testing.T) {
	cfg, err := load(lookup(localEnv()))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	for name, value := range map[string]time.Duration{
		"Interval":          cfg.Reconciler.Interval,
		"PendingTimeout":    cfg.Reconciler.PendingTimeout,
		"QueuedTimeout":     cfg.Reconciler.QueuedTimeout,
		"ProcessingTimeout": cfg.Reconciler.ProcessingTimeout,
		"ValidationTimeout": cfg.Reconciler.ValidationTimeout,
	} {
		if value <= 0 {
			t.Errorf("%s is %v: a zero here sweeps work that has not had time to report",
				name, value)
		}
	}
	if cfg.Reconciler.Batch <= 0 {
		t.Errorf("Batch is %d, so a pass would sweep nothing", cfg.Reconciler.Batch)
	}
}

// ...and each of them has to be settable, which is the half the defect above
// also broke: the variable existed, was documented in .env.example, and was
// read from a map it was never put into.
func TestEveryReconcilerTimeoutCanBeSet(t *testing.T) {
	env := localEnv()
	env["HIDEVIDEO_RECONCILE_INTERVAL_SEC"] = "11"
	env["HIDEVIDEO_RECONCILE_PENDING_SEC"] = "22"
	env["HIDEVIDEO_RECONCILE_QUEUED_SEC"] = "33"
	env["HIDEVIDEO_RECONCILE_PROCESSING_SEC"] = "44"
	env["HIDEVIDEO_RECONCILE_VALIDATION_SEC"] = "55"
	env["HIDEVIDEO_RECONCILE_BATCH"] = "66"

	cfg, err := load(lookup(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	for name, pair := range map[string][2]time.Duration{
		"Interval":          {cfg.Reconciler.Interval, 11 * time.Second},
		"PendingTimeout":    {cfg.Reconciler.PendingTimeout, 22 * time.Second},
		"QueuedTimeout":     {cfg.Reconciler.QueuedTimeout, 33 * time.Second},
		"ProcessingTimeout": {cfg.Reconciler.ProcessingTimeout, 44 * time.Second},
		"ValidationTimeout": {cfg.Reconciler.ValidationTimeout, 55 * time.Second},
	} {
		if pair[0] != pair[1] {
			t.Errorf("%s: got %v, want %v — the variable is not reaching the field",
				name, pair[0], pair[1])
		}
	}
	if cfg.Reconciler.Batch != 66 {
		t.Errorf("Batch: got %d, want 66", cfg.Reconciler.Batch)
	}
}

// Remote databases must be reached over verified TLS. A wrong or missing
// sslmode here is how a deployment ends up trusting whatever certificate it is
// handed.
func TestRemoteDatabaseRequiresVerifiedTLS(t *testing.T) {
	base := func() map[string]string {
		return map[string]string{
			"HIDEVIDEO_ENVIRONMENT": "production",
			"AUTH_SECRET_KEY":       "s",
			"DATABASE_URL":          "postgresql://u:p@db.prod.example.com:5432/postgres",
		}
	}

	if _, err := load(lookup(base())); err == nil {
		t.Error("remote database without sslmode was accepted")
	}

	env := base()
	env["DATABASE_URL"] += "?sslmode=require"
	if _, err := load(lookup(env)); err == nil {
		t.Error("sslmode=require was accepted; only verify-full authenticates the server")
	}

	env = base()
	env["DATABASE_URL"] += "?sslmode=verify-full"
	if _, err := load(lookup(env)); err == nil {
		t.Error("verify-full without PGSSLROOTCERT was accepted")
	}

	env = base()
	env["DATABASE_URL"] += "?sslmode=verify-full"
	env["PGSSLROOTCERT"] = "/etc/ssl/prod-ca.crt"
	if _, err := load(lookup(env)); err != nil {
		t.Errorf("verify-full with a root cert should be accepted: %v", err)
	}
}

// Loopback databases are exempt, otherwise local development would demand
// certificates it has no way to produce.
func TestLocalDatabaseSkipsTLSRequirement(t *testing.T) {
	if _, err := load(lookup(localEnv())); err != nil {
		t.Errorf("local database should not require TLS settings: %v", err)
	}
}

// Python's DATABASE_URL names an explicit SQLAlchemy driver; pgx cannot parse
// that form. Both stacks read the same variable during the cutover, so Go has
// to accept Python's spelling rather than require a second variable that could
// drift out of sync.
func TestNormalizeDatabaseURLStripsSQLAlchemyDriver(t *testing.T) {
	cases := map[string]string{
		"postgresql+psycopg://u:p@local-db:5432/db": "postgresql://u:p@local-db:5432/db",
		"postgresql+asyncpg://u:p@h:5432/db":        "postgresql://u:p@h:5432/db",
		"postgres+psycopg2://u:p@h:5432/db":         "postgres://u:p@h:5432/db",
		// Already-plain URLs and query strings must pass through untouched.
		"postgresql://u:p@h:5432/db":                        "postgresql://u:p@h:5432/db",
		"postgresql://u:p@h:5432/db?sslmode=verify-full":    "postgresql://u:p@h:5432/db?sslmode=verify-full",
		"postgresql+psycopg://u:p@h/db?sslmode=verify-full": "postgresql://u:p@h/db?sslmode=verify-full",
		"":          "",
		"not-a-url": "not-a-url",
	}
	for input, want := range cases {
		if got := NormalizeDatabaseURL(input); got != want {
			t.Errorf("NormalizeDatabaseURL(%q) = %q, want %q", input, got, want)
		}
	}
}

// The normalisation must survive Load, or the pool still gets the form pgx
// rejects.
func TestLoadNormalizesSQLAlchemyDSN(t *testing.T) {
	env := localEnv()
	env["DATABASE_URL"] = "postgresql+psycopg://u:p@local-db:5432/hidevideo_local"
	cfg, err := load(lookup(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if strings.Contains(cfg.DatabaseURL, "+psycopg") {
		t.Errorf("driver suffix survived Load: %q", cfg.DatabaseURL)
	}
}

func TestLoadRoutesDirectSupabaseDSNThroughSessionPooler(t *testing.T) {
	env := localEnv()
	env["HIDEVIDEO_ENVIRONMENT"] = "production"
	env["DATABASE_URL"] = "postgresql://postgres:p%40ss%23word@db.fgivfgmkvehocjgweckz.supabase.co:5432/postgres?sslmode=verify-full"
	env["PGSSLROOTCERT"] = "/etc/ssl/prod-ca.crt"
	env["HIDEVIDEO_SUPABASE_POOLER_HOST"] = "aws-0-us-west-2.pooler.supabase.com"
	cfg, err := load(lookup(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	want := "postgresql://postgres.fgivfgmkvehocjgweckz:p%40ss%23word@aws-0-us-west-2.pooler.supabase.com:5432/postgres?sslmode=verify-full"
	if cfg.DatabaseURL != want {
		t.Errorf("DatabaseURL = %q, want %q", cfg.DatabaseURL, want)
	}
}

func TestLoadLeavesPoolerDSNUnchanged(t *testing.T) {
	env := localEnv()
	env["HIDEVIDEO_ENVIRONMENT"] = "production"
	env["DATABASE_URL"] = "postgresql://postgres.fgivfgmkvehocjgweckz:p@aws-0-us-west-2.pooler.supabase.com:5432/postgres?sslmode=verify-full"
	env["PGSSLROOTCERT"] = "/etc/ssl/prod-ca.crt"
	env["HIDEVIDEO_SUPABASE_POOLER_HOST"] = "aws-0-us-west-2.pooler.supabase.com"
	cfg, err := load(lookup(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.DatabaseURL != env["DATABASE_URL"] {
		t.Errorf("DatabaseURL changed: %q", cfg.DatabaseURL)
	}
}

func TestLoadRepairsWrappedPoolerHostname(t *testing.T) {
	env := localEnv()
	env["HIDEVIDEO_ENVIRONMENT"] = "production"
	env["DATABASE_URL"] = "postgresql://postgres.fgivfgmkvehocjgweckz:p@aws-\n    0-us-west-2.pooler.supabase.com:5432/postgres?sslmode=verify-full"
	env["PGSSLROOTCERT"] = "/etc/ssl/prod-ca.crt"
	env["HIDEVIDEO_SUPABASE_POOLER_HOST"] = "aws-0-us-west-2.pooler.supabase.com"
	cfg, err := load(lookup(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	want := "postgresql://postgres.fgivfgmkvehocjgweckz:p@aws-0-us-west-2.pooler.supabase.com:5432/postgres?sslmode=verify-full"
	if cfg.DatabaseURL != want {
		t.Errorf("DatabaseURL = %q, want %q", cfg.DatabaseURL, want)
	}
}

// The session lifetime has to track Python's, or a cookie issued by one stack
// would outlive what the other calls a session.
func TestTokenTTL(t *testing.T) {
	cases := []struct {
		raw     string
		want    string
		wantErr bool
	}{
		{raw: "", want: "12h0m0s"},
		{raw: "43200", want: "12h0m0s"},
		{raw: "60", want: "1m0s"},
		// A value an operator meant as a duration must be loud, not silently
		// replaced by the default they were trying to change.
		{raw: "12h", wantErr: true},
		{raw: "0", wantErr: true},
		{raw: "-1", wantErr: true},
	}

	for _, tc := range cases {
		env := localEnv()
		if tc.raw != "" {
			env["AUTH_TOKEN_TTL"] = tc.raw
		}
		cfg, err := load(lookup(env))
		if tc.wantErr {
			if err == nil {
				t.Errorf("AUTH_TOKEN_TTL=%q was accepted", tc.raw)
			}
			continue
		}
		if err != nil {
			t.Errorf("AUTH_TOKEN_TTL=%q: %v", tc.raw, err)
			continue
		}
		if got := cfg.TokenTTL.String(); got != tc.want {
			t.Errorf("AUTH_TOKEN_TTL=%q: got %s, want %s", tc.raw, got, tc.want)
		}
	}
}

// The TOTP key is optional at load time — a deployment with nobody enrolled has
// no secrets to open — and the user store is what fails closed when a row
// actually carries one.
func TestTOTPKeyIsOptional(t *testing.T) {
	cfg, err := load(lookup(localEnv()))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.TOTPEncryptionKey != "" {
		t.Errorf("expected no key, got %q", cfg.TOTPEncryptionKey)
	}

	env := localEnv()
	env["TOTP_ENCRYPTION_KEY"] = "aBQyM4dRZ_aMBxG9Vp0eDx7-p2vFKfKzZgXCXnJVCsM="
	cfg, err = load(lookup(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.TOTPEncryptionKey != env["TOTP_ENCRYPTION_KEY"] {
		t.Errorf("key not carried through: %q", cfg.TOTPEncryptionKey)
	}
}

// Both stacks gate on the Alembic revision, and they read the same database.
// If they disagree, one of them serves maintenance to every request while the
// other serves traffic — so the two constants have to move together, and this
// is the only place that notices when they do not.
// The origins a browser may drive a state-changing request from. Normalising
// them at load means the comparison in httpapi is against the form a browser
// actually sends, whatever form the operator wrote.
//
// These use a production environment rather than localEnv(), because local
// isolation mode validates this variable itself — it requires local hosts — and
// that check runs before the parse, so a local environment cannot show what the
// parse does.
func originEnv(value string) map[string]string {
	env := map[string]string{
		"HIDEVIDEO_ENVIRONMENT": "production",
		"AUTH_SECRET_KEY":       "s",
		"DATABASE_URL":          "postgresql://u:p@db.prod.example.com:5432/postgres?sslmode=verify-full",
		"PGSSLROOTCERT":         "/etc/ssl/prod-ca.crt",
	}
	if value != "" {
		env["ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"] = value
	}
	return env
}

func TestAllowedOriginsAreNormalised(t *testing.T) {
	cfg, err := load(lookup(originEnv(
		"HTTPS://HideVideo.pro:443/, http://localhost:3000 ,https://x.example:8443")))
	if err != nil {
		t.Fatalf("loading: %v", err)
	}

	want := []string{"https://hidevideo.pro", "http://localhost:3000", "https://x.example:8443"}
	if len(cfg.AllowedOrigins) != len(want) {
		t.Fatalf("got %v, want %v", cfg.AllowedOrigins, want)
	}
	for i, expected := range want {
		if cfg.AllowedOrigins[i] != expected {
			t.Errorf("origin %d: got %q, want %q", i, cfg.AllowedOrigins[i], expected)
		}
	}
}

// Empty is the default, and it means "compare against the request's Host" —
// what both Origin checks did before anything read this variable.
func TestAllowedOriginsDefaultsToEmpty(t *testing.T) {
	cfg, err := load(lookup(originEnv("")))
	if err != nil {
		t.Fatalf("loading: %v", err)
	}
	if len(cfg.AllowedOrigins) != 0 {
		t.Errorf("expected no configured origins, got %v", cfg.AllowedOrigins)
	}
}

// A typo that silently disabled an Origin check would be the worst way to find
// out, so a malformed value aborts the boot the way a bad CIDR does.
func TestAMalformedAllowedOriginAbortsTheBoot(t *testing.T) {
	for _, value := range []string{
		"hidevideo.pro",                    // no scheme, so no origin
		"ftp://hidevideo.pro",              // not a scheme a browser sends
		"https://",                         // no host
		"https://hidevideo.pro, not a url", // one good entry does not excuse the other
	} {
		if _, err := load(lookup(originEnv(value))); err == nil {
			t.Errorf("%q should not be accepted as an origin list", value)
		}
	}
}

func TestExpectedRevisionMatchesPython(t *testing.T) {
	source, err := os.ReadFile("../../../backend/persistence/database.py")
	if err != nil {
		t.Skipf("python backend not present: %v", err)
	}

	// expected_revision: str = "0009"
	pattern := regexp.MustCompile(`expected_revision:\s*str\s*=\s*"([^"]+)"`)
	match := pattern.FindSubmatch(source)
	if match == nil {
		t.Fatal("could not find expected_revision in backend/persistence/database.py")
	}

	if got := string(match[1]); got != ExpectedRevision {
		t.Errorf("revision gates disagree: go expects %q, python expects %q — "+
			"whichever is behind will serve maintenance against the other's schema",
			ExpectedRevision, got)
	}
}

// Unset is the normal case, including locally: presigning then falls back to
// R2_ENDPOINT_URL, which the guard already checks.
func TestPublicEndpointIsOptional(t *testing.T) {
	env := localEnv()
	delete(env, "R2_PUBLIC_ENDPOINT_URL")
	if err := ValidateIsolation(getter(env)); err != nil {
		t.Fatalf("an unset public endpoint was rejected: %v", err)
	}

	env["R2_PUBLIC_ENDPOINT_URL"] = "http://127.0.0.1:9000"
	if err := ValidateIsolation(getter(env)); err != nil {
		t.Fatalf("a loopback public endpoint was rejected: %v", err)
	}
}

// The shadow flag is the one switch in this file that has to be wrong in the
// safe direction. A deployment that meant to shadow and applied has written
// subscriptions nobody has diffed; there is no re-run that repairs that.
func TestBillingShadowIsOnUnlessItIsExplicitlyTurnedOff(t *testing.T) {
	for _, value := range []string{"", "1", "true", "shadow", "off", "false"} {
		env := map[string]string{"HIDEVIDEO_BILLING_SHADOW": value}
		if !hublaConfig(getter(env)).Shadow {
			t.Errorf("HIDEVIDEO_BILLING_SHADOW=%q left shadow mode off", value)
		}
	}
	// Only an exact "0" turns it off — the same spelling every other flag in
	// this file is enabled with, read the same trimmed way.
	for _, value := range []string{"0", " 0 "} {
		env := map[string]string{"HIDEVIDEO_BILLING_SHADOW": value}
		if hublaConfig(getter(env)).Shadow {
			t.Errorf("HIDEVIDEO_BILLING_SHADOW=%q did not turn shadow mode off", value)
		}
	}
}

// The gate on POST /api/process defaults to on, and only an exact "0" opens it.
// It is spelled `!= "0"` rather than `== "1"` on purpose: a typo has to leave
// the strict behaviour in place, because the lax one dispatches jobs against
// bytes nothing has inspected.
func TestUploadValidationIsRequiredUnlessItIsExplicitlyTurnedOff(t *testing.T) {
	for _, value := range []string{"", "1", "true", "yes", "off", "false"} {
		env := localEnv()
		env["HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION"] = value
		cfg, err := load(lookup(env))
		if err != nil {
			t.Fatalf("HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION=%q: %v", value, err)
		}
		if !cfg.RequireUploadValidation {
			t.Errorf("HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION=%q left the gate open", value)
		}
	}
	for _, value := range []string{"0", " 0 "} {
		env := localEnv()
		env["HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION"] = value
		cfg, err := load(lookup(env))
		if err != nil {
			t.Fatalf("HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION=%q: %v", value, err)
		}
		if cfg.RequireUploadValidation {
			t.Errorf("HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION=%q did not open the gate", value)
		}
	}
}

// Configured is what registers the route, so it has to refuse everything
// HublaSettings.from_env refuses: a guessable token, a missing plan, and two
// products sharing an id — which would file one plan's payments under another.
func TestBillingIsOnlyConfiguredWhenTheWholeMappingIs(t *testing.T) {
	complete := map[string]string{
		"HUBLA_WEBHOOK_TOKEN":        strings.Repeat("t", 32),
		"HUBLA_PRODUCT_ESSENTIAL":    "hubla-essential",
		"HUBLA_PRODUCT_PROFESSIONAL": "hubla-professional",
		"HUBLA_PRODUCT_SCALE":        "hubla-scale",
	}
	cfg := hublaConfig(getter(complete))
	if !cfg.Configured() || !cfg.Present() {
		t.Fatalf("a complete environment was rejected: %+v", cfg)
	}
	if cfg.ProductPlans["hubla-scale"] != "scale" {
		t.Errorf("product mapping: %v", cfg.ProductPlans)
	}

	for name, mutate := range map[string]func(map[string]string){
		"no token":        func(env map[string]string) { delete(env, "HUBLA_WEBHOOK_TOKEN") },
		"short token":     func(env map[string]string) { env["HUBLA_WEBHOOK_TOKEN"] = strings.Repeat("t", 31) },
		"missing product": func(env map[string]string) { delete(env, "HUBLA_PRODUCT_SCALE") },
		"duplicate product": func(env map[string]string) {
			env["HUBLA_PRODUCT_SCALE"] = env["HUBLA_PRODUCT_ESSENTIAL"]
		},
	} {
		env := map[string]string{}
		for key, value := range complete {
			env[key] = value
		}
		mutate(env)
		if hublaConfig(getter(env)).Configured() {
			t.Errorf("%s: reported as configured", name)
		}
	}

	// Nothing set at all is not a misconfiguration: it is a deployment where
	// billing is Python's job, and it must not be reported as one to fix.
	if hublaConfig(getter(map[string]string{})).Present() {
		t.Error("an empty environment reported billing as present")
	}
}

// Empty must mean "trust nothing", because that is what every deployment ran
// before this setting existed. A default that read a header would hand any
// caller a fresh login-lockout key on the first boot after an upgrade.
func TestTrustedProxiesAreEmptyByDefault(t *testing.T) {
	cfg, err := load(lookup(localEnv()))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if len(cfg.TrustedProxies) != 0 {
		t.Errorf("trusted proxies: got %v, want none", cfg.TrustedProxies)
	}
}

// A typo here is the worst kind: the app boots, keeps serving, and quietly
// keys every caller behind the proxy on the proxy's own address — one lockout
// bucket for the whole internet, discovered only when somebody is locked out
// of an account they never touched. So it has to stop the deploy instead.
func TestAMalformedTrustedProxyRangeRefusesToBoot(t *testing.T) {
	for _, raw := range []string{
		"not-an-address",
		"10.0.0.0/33",
		"10.0.0.0/",
		"300.1.1.1",
		"2001:db8::/129",
		// Comma-separated, not space-separated: a list that looks right and
		// parses as one nonsense entry must not be read as its first range.
		"10.0.0.0/8 192.0.2.0/24",
		// One good entry does not excuse the other.
		"10.0.0.0/8,nonsense",
	} {
		env := localEnv()
		env["HIDEVIDEO_TRUSTED_PROXIES"] = raw
		if _, err := load(lookup(env)); err == nil {
			t.Errorf("HIDEVIDEO_TRUSTED_PROXIES=%q was accepted", raw)
		}
	}
}

// The forms an operator actually writes. A bare address is one proxy, and a
// range written with host bits set is the network they described — refusing
// either would push them into hand-deriving a prefix, which is a step that can
// go wrong in a direction nothing here could detect.
func TestTrustedProxyRangesAcceptAnAddressAndNormaliseHostBits(t *testing.T) {
	cases := []struct {
		raw  string
		want string
	}{
		{raw: "10.0.0.7", want: "10.0.0.7/32"},
		{raw: "2001:db8::1", want: "2001:db8::1/128"},
		{raw: "10.1.2.3/8", want: "10.0.0.0/8"},
		{raw: "2400:cb00::/32", want: "2400:cb00::/32"},
		// An IPv4 proxy written in its mapped spelling is the IPv4 host, which
		// is the form clientIP reduces a peer to before matching.
		{raw: "::ffff:10.0.0.7", want: "10.0.0.7/32"},
	}
	for _, tc := range cases {
		env := localEnv()
		env["HIDEVIDEO_TRUSTED_PROXIES"] = tc.raw
		cfg, err := load(lookup(env))
		if err != nil {
			t.Errorf("HIDEVIDEO_TRUSTED_PROXIES=%q: %v", tc.raw, err)
			continue
		}
		if len(cfg.TrustedProxies) != 1 || cfg.TrustedProxies[0].String() != tc.want {
			t.Errorf("HIDEVIDEO_TRUSTED_PROXIES=%q: got %v, want [%s]",
				tc.raw, cfg.TrustedProxies, tc.want)
		}
	}
}
