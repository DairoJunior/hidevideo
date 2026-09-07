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
	"net/netip"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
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
// /health/ready reports not-ready when the database is *behind* it, so a
// rollout cannot silently serve traffic against a schema that lacks what it
// reads. A schema ahead of it is served: see db.revisionAtLeast for why the
// rule is "at least" rather than equality, and for the expand/contract
// discipline that makes it safe.
// Kept in lockstep with backend/persistence/database.py's expected_revision.
const ExpectedRevision = "0011"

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

	// AllowedOrigins are the origins a browser may drive a state-changing
	// request from: the admin mutations and the progress WebSocket upgrade. Each
	// entry is a normalised scheme://host.
	//
	// Read from ADVERSARIAL_VIDEO_ALLOWED_ORIGINS, which the Python stack already
	// uses for the same question and which this file already validated in local
	// isolation mode without anything reading it in production. A second variable
	// meaning the same thing would be one more way for the two stacks to
	// disagree about which origins are ours.
	//
	// Empty — the default — means "compare the Origin to the Host the request
	// arrived on", which is what both checks did before this was read and is
	// correct for an edge that passes requests through: Cloudflare forwards the
	// original Host, so on the public hostname the two agree. It stops being
	// correct the moment anything fetches the origin server by its own name
	// instead — a Worker or Pages Function doing fetch(flyURL, request), which
	// cannot be made to preserve Host — because then Host is the Fly hostname
	// while Origin is still the public one, and every admin mutation 403s and
	// every socket upgrade is refused.
	//
	// A value that does not parse as scheme://host aborts the boot, for the same
	// reason a bad CIDR in HIDEVIDEO_TRUSTED_PROXIES does: a typo that silently
	// disabled an Origin check would be the worst way to find out. That is a
	// change for a deployment that had a malformed entry here and got away with
	// it while nothing read the variable.
	AllowedOrigins []string

	// TrustedProxies are the ranges whose forwarded client address may be
	// believed. Empty — the default — means no forwarded header is read at all
	// and the login limiter keys on the direct peer, which is what every
	// deployment did before this setting existed; see httpapi.clientIP for why
	// the two simpler answers are both wrong in production.
	TrustedProxies []netip.Prefix

	// Fernet key protecting users.totp_secret_encrypted. Optional: a
	// deployment with no 2FA enrolled has no secrets to open. When a row does
	// carry one and this is unset, the read fails closed rather than logging
	// the user in without their second factor.
	TOTPEncryptionKey string

	// Shared secret the workers present on /internal/* callbacks. They
	// hold no database credentials, so this is the only thing standing between
	// an unauthenticated caller and a job-state write.
	InternalToken string

	// EdgeAuthToken is the secret the Cloudflare Worker injects on every request
	// it proxies, and without which the published API surface refuses to answer.
	// It exists because the Fly hostname answers the internet directly, so every
	// control at the edge — the login rate limit, the Managed Ruleset, the custom
	// rules — is bypassed by anyone who addresses the origin by name.
	//
	// Empty — the default — disables the check entirely, which is what every
	// deployment did before this existed and what the local stack still does:
	// there is no Worker in front of compose, and a local stack that demanded a
	// header nothing sends would refuse every request.
	//
	// What it does *not* protect is /internal/* and /health/*, and that is not an
	// oversight. Runpod workers reach the callbacks at the Fly hostname without
	// traversing Cloudflare at all — engine/runpod_handler.py documents
	// HIDEVIDEO_API_BASE_URL as the Fly hostname for exactly that reason — so
	// requiring an edge header there would break every callback, and giving the
	// workers the header would put it in a worker container and destroy the one
	// thing it asserts: that the request came through the edge. /internal/* keeps
	// InternalToken as its only control. Closing *that* needs Fly private
	// networking; see deploy/cloudflare/README.md.
	EdgeAuthToken string

	// DirectR2Upload gates the browser-to-bucket upload path, mirroring
	// backend/config.py::DIRECT_R2_UPLOAD_ENABLED. Off means the multipart
	// routes are not served at all and the client falls back to the legacy
	// upload, which is why the flag exists.
	DirectR2Upload bool
	// DesktopPairing gates /api/desktop/*, mirroring
	// backend/config.py. Off means the routes are not registered.
	DesktopPairing bool

	// RequireUploadValidation gates POST /api/process on a worker having opened
	// the file.
	//
	// On unless explicitly turned off, because off means a job can be dispatched
	// against bytes nothing has inspected — and a validation that later rejects
	// deletes the object out from under the running job. Off is for a deployment
	// with no validate pool, where leaving it on refuses every upload forever:
	// the gate has exactly one implementation and it lives on a worker.
	RequireUploadValidation bool

	// Hubla is the billing webhook's environment. Unset means the route is not
	// registered at all and billing stays whole on Python, which is where the
	// cutover plan leaves it until a human moves the URL.
	Hubla HublaConfig

	// Bucket credentials, read from the same R2_* variables the Python app
	// reads so both stacks address the same objects.
	Bucket BucketConfig

	// Upload admission and chunking, from the same HIDEVIDEO_* variables.
	Uploads UploadConfig

	// Enqueue admission limits, from backend/config.py.
	Jobs JobConfig

	// Reconciler timings.
	Reconciler ReconcilerConfig

	// Worker platform. Empty means no dispatcher is built and an admitted job
	// stays pending for the Postgres lease worker.
	Worker WorkerConfig

	// Label recorded on job_results.storage_backend. The worker does not know
	// which bucket this deployment points at, so the control plane supplies it.
	// Mirrors engine/config.py::get_object_storage_backend.
	ObjectStorageBackend string
}

// BucketConfig is the S3-compatible endpoint holding uploads and results.
type BucketConfig struct {
	Endpoint        string
	Bucket          string
	AccessKeyID     string
	SecretAccessKey string
	Region          string
	// Where a browser reaches the bucket, when that differs from where this
	// process does. Empty in production; see objectstore.Config.PublicEndpoint.
	PublicEndpoint string
}

// Configured reports whether every value needed to reach the bucket is set.
// Mirrors get_r2_settings, which raises when any of the four is missing.
func (b BucketConfig) Configured() bool {
	return b.Endpoint != "" && b.Bucket != "" && b.AccessKeyID != "" && b.SecretAccessKey != ""
}

// UploadConfig carries the limits both stacks enforce on an upload.
type UploadConfig struct {
	PartSizeBytes        int64
	URLTTL               time.Duration
	MaxVideoBytes        int64
	MaxImageBytes        int64
	MaxIncompletePerUser int
	MaxTotalStorageBytes int64
	Retention            time.Duration
}

// ReconcilerConfig is how patient the sweep is. The defaults are deliberately
// generous: sweeping too eagerly restarts a job that was working, throwing
// away the GPU time it had already spent.
type ReconcilerConfig struct {
	Interval          time.Duration
	PendingTimeout    time.Duration
	QueuedTimeout     time.Duration
	ProcessingTimeout time.Duration
	ValidationTimeout time.Duration
	Batch             int
}

// WorkerConfig wires the deployed task queues. One URL per worker profile,
// because each pool is its own deployment with its own image — that
// separation is what keeps the CPU pool from paying for CUDA.
type WorkerConfig struct {
	Token    string
	PoolURLs map[string]string
}

// Configured reports whether dispatch can be attempted at all.
func (b WorkerConfig) Configured() bool {
	return b.Token != "" && len(b.PoolURLs) > 0
}

// HublaConfig is the billing webhook's environment, mirroring
// backend/billing/hubla.py::HublaSettings.from_env.
type HublaConfig struct {
	WebhookToken string
	// ProductPlans maps a Hubla product id to a plan slug. The product ids are
	// per-deployment and belong in the environment; the slugs are code, and
	// they are backend/billing/catalog.py's PLANS keys.
	ProductPlans map[string]string

	// Shadow decides what the webhook does rather than whether it is served,
	// and it is the one flag in this file that is on unless it is switched off.
	// Every other flag here defaults to the state that serves less; this one
	// defaults to the state that *writes* less, because the two mistakes are
	// not comparable. A deployment that meant to shadow and applied for real
	// has written subscriptions from a port nobody has diffed yet, and there is
	// no re-run that repairs a wrong entitlement or an unattributed payment. A
	// deployment that meant to apply and shadowed has a row saying so.
	Shadow bool
}

// hublaTokenMinRunes is the floor HublaSettings.from_env applies. The webhook
// is a public, unauthenticated-until-this-token endpoint, so a short secret is
// the only thing between a stranger and a subscription write. Counted in runes
// because Python counts characters: sixteen emoji are thirty-two bytes and a
// token Python refuses must not be a token this accepts.
const hublaTokenMinRunes = 32

// hublaProducts is the environment-to-slug mapping. All three must be present
// and distinct: a missing one silently sends that plan's payments into
// unknown_product, and two sharing an id would file one plan's payments under
// another's.
var hublaProducts = map[string]string{
	"HUBLA_PRODUCT_ESSENTIAL":    "essential",
	"HUBLA_PRODUCT_PROFESSIONAL": "professional",
	"HUBLA_PRODUCT_SCALE":        "scale",
}

// Present reports whether anything about billing was configured here. It is
// what tells "billing is not this deployment's job" apart from "billing was
// configured and got it wrong", which deserve different log lines.
func (h HublaConfig) Present() bool {
	return h.WebhookToken != "" || len(h.ProductPlans) > 0
}

// Configured is the fail-closed predicate: the route is registered only when
// every refusal from_env raises is satisfied. Reported rather than fatal,
// because billing is one surface out of a dozen — refusing to boot over a
// half-typed HUBLA_* would take auth, uploads and jobs down with it, and the
// edge is still sending the webhook to Python anyway.
func (h HublaConfig) Configured() bool {
	return utf8.RuneCountInString(h.WebhookToken) >= hublaTokenMinRunes &&
		len(h.ProductPlans) == len(hublaProducts)
}

// JobConfig bounds how much work one account, and the whole install, may have
// in flight at once.
type JobConfig struct {
	MaxActivePerUser int
	MaxPendingGlobal int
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
		Environment:       strings.ToLower(get("HIDEVIDEO_ENVIRONMENT")),
		Addr:              firstNonEmpty(get("HIDEVIDEO_API_ADDR"), ":8080"),
		DatabaseURL:       get("DATABASE_URL"),
		AuthSecret:        []byte(get("AUTH_SECRET_KEY")),
		CookieName:        firstNonEmpty(get("AUTH_COOKIE_NAME"), "adv_session"),
		CookieSecure:      get("AUTH_COOKIE_SECURE") == "1",
		TOTPEncryptionKey: get("TOTP_ENCRYPTION_KEY"),
		InternalToken:     get("HIDEVIDEO_INTERNAL_API_TOKEN"),
		EdgeAuthToken:     get("HIDEVIDEO_EDGE_AUTH_TOKEN"),
		DirectR2Upload:    get("HIDEVIDEO_DIRECT_R2_UPLOAD") == "1",
		DesktopPairing:    get("HIDEVIDEO_DESKTOP_PAIRING") == "1",
		// `!= "0"`, not `== "1"`: this one defaults to on, so a typo has to
		// fail towards refusing an unchecked file rather than admitting one.
		RequireUploadValidation: get("HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION") != "0",
		Hubla:                   hublaConfig(get),
		Bucket: BucketConfig{
			Endpoint:        get("R2_ENDPOINT_URL"),
			Bucket:          get("R2_BUCKET"),
			AccessKeyID:     get("R2_ACCESS_KEY_ID"),
			SecretAccessKey: get("R2_SECRET_ACCESS_KEY"),
			Region:          firstNonEmpty(get("R2_REGION"), "auto"),
			PublicEndpoint:  get("R2_PUBLIC_ENDPOINT_URL"),
		},
		ObjectStorageBackend: firstNonEmpty(strings.ToLower(get("OBJECT_STORAGE_BACKEND")), "r2"),
	}

	ttl, err := tokenTTL(get("AUTH_TOKEN_TTL"))
	if err != nil {
		return Config{}, err
	}
	cfg.TokenTTL = ttl

	trusted, err := trustedProxies(get("HIDEVIDEO_TRUSTED_PROXIES"))
	if err != nil {
		return Config{}, err
	}
	cfg.TrustedProxies = trusted

	origins, err := allowedOrigins(get("ADVERSARIAL_VIDEO_ALLOWED_ORIGINS"))
	if err != nil {
		return Config{}, err
	}
	cfg.AllowedOrigins = origins

	uploadCfg, err := uploadConfig(get)
	if err != nil {
		return Config{}, err
	}
	cfg.Uploads = uploadCfg

	activePerUser, err := positiveInt(get("HIDEVIDEO_MAX_ACTIVE_JOBS_PER_USER"), defaultMaxActivePerUser, "HIDEVIDEO_MAX_ACTIVE_JOBS_PER_USER")
	if err != nil {
		return Config{}, err
	}
	pendingGlobal, err := positiveInt(get("HIDEVIDEO_MAX_PENDING_JOBS_GLOBAL"), defaultMaxPendingGlobal, "HIDEVIDEO_MAX_PENDING_JOBS_GLOBAL")
	if err != nil {
		return Config{}, err
	}
	cfg.Jobs = JobConfig{
		MaxActivePerUser: int(activePerUser),
		MaxPendingGlobal: int(pendingGlobal),
	}

	reconcilerCfg, err := reconcilerConfig(get)
	if err != nil {
		return Config{}, err
	}
	cfg.Reconciler = reconcilerCfg

	cfg.Worker = WorkerConfig{Token: get("HIDEVIDEO_WORKER_API_TOKEN"), PoolURLs: map[string]string{}}
	for pool, name := range map[string]string{
		"cpu":     "HIDEVIDEO_WORKER_URL_CPU",
		"cuda":    "HIDEVIDEO_WORKER_URL_CUDA",
		"whisper": "HIDEVIDEO_WORKER_URL_WHISPER",
		// Its own endpoint, not a pool: upload validation is separate work.
		"validate": "HIDEVIDEO_WORKER_URL_VALIDATE",
		// Likewise the two media-task deployments. Same handler code, two
		// images: the ffmpeg kinds must not pay for torch, and the face
		// embedding cannot run without it.
		"media-cpu":  "HIDEVIDEO_WORKER_URL_MEDIA_CPU",
		"media-cuda": "HIDEVIDEO_WORKER_URL_MEDIA_CUDA",
	} {
		if url := get(name); url != "" {
			cfg.Worker.PoolURLs[pool] = url
		}
	}
	if len(cfg.Worker.PoolURLs) > 0 && cfg.Worker.Token == "" {
		// A URL with no token would dispatch every job into a 401. Louder to
		// refuse at boot than to fail one job at a time.
		return Config{}, errors.New("config: HIDEVIDEO_WORKER_API_TOKEN is required when a pool URL is set")
	}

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
	cfg.DatabaseURL = NormalizeDatabaseURL(cfg.DatabaseURL)
	cfg.DatabaseURL = normalizeDatabaseAuthorityWhitespace(cfg.DatabaseURL)
	if err := requireVerifiedTLS(cfg.DatabaseURL, cfg.Environment, get); err != nil {
		return Config{}, err
	}
	cfg.DatabaseURL, err = routeSupabaseDatabaseURL(cfg.DatabaseURL, get("HIDEVIDEO_SUPABASE_POOLER_HOST"))
	if err != nil {
		return Config{}, err
	}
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

// trustedProxies parses HIDEVIDEO_TRUSTED_PROXIES, the ranges whose forwarded
// client address httpapi.clientIP is allowed to believe.
//
// A malformed entry is fatal rather than skipped, because nothing downstream
// would ever report it: the app would keep serving, every request arriving
// through that proxy would key on the proxy's own address, and the per-IP half
// of the login lockout would quietly collapse onto a single bucket shared by
// the whole internet. That is the exact failure this setting exists to prevent,
// so a typo has to stop the deploy rather than switch the protection off.
func trustedProxies(raw string) ([]netip.Prefix, error) {
	var trusted []netip.Prefix
	for _, entry := range splitList(raw) {
		prefix, err := parseTrustedRange(entry)
		if err != nil {
			return nil, fmt.Errorf(
				"config: HIDEVIDEO_TRUSTED_PROXIES entry %q is not a CIDR range or an address", entry)
		}
		trusted = append(trusted, prefix)
	}
	return trusted, nil
}

// parseTrustedRange accepts a CIDR range or a bare address.
//
// A bare address becomes a single-host range because "10.0.0.7" is what an
// operator writes for one proxy, and refusing it would push them into
// appending the "/32" or "/128" that matches the family they happen to be on —
// a step that is easy to get wrong in a direction nothing here could detect.
// Masked so a range written with host bits set ("10.0.0.7/8") means the network
// the operator described rather than a prefix that compares oddly.
func parseTrustedRange(entry string) (netip.Prefix, error) {
	if addr, err := netip.ParseAddr(entry); err == nil {
		// Unmapped first: an operator writing ::ffff:10.0.0.7 means the IPv4
		// host, and that is the form clientIP reduces a peer to before matching.
		addr = addr.Unmap()
		return netip.PrefixFrom(addr, addr.BitLen()), nil
	}
	prefix, err := netip.ParsePrefix(entry)
	if err != nil {
		return netip.Prefix{}, err
	}
	return prefix.Masked(), nil
}

// Defaults from backend/config.py. Kept in step so a deployment that sets none
// of these behaves identically on either stack.
const (
	defaultPartSizeBytes    = 16 * 1024 * 1024
	defaultURLTTLSeconds    = 1800
	defaultMaxVideoMB       = 300
	defaultMaxImageMB       = 20
	defaultMaxIncomplete    = 3
	defaultMaxStorageMB     = 5000
	defaultUploadRetentionH = 24
	defaultMaxActivePerUser = 2
	defaultMaxPendingGlobal = 100
)

// uploadConfig reads the upload limits. Each is fatal when malformed rather
// than silently defaulted: an operator who set a value meant to change it, and
// quietly ignoring a typo would let an upload through that they had tried to
// forbid.
func uploadConfig(get func(string) string) (UploadConfig, error) {
	partSize, err := positiveInt(get("HIDEVIDEO_MULTIPART_PART_BYTES"), defaultPartSizeBytes, "HIDEVIDEO_MULTIPART_PART_BYTES")
	if err != nil {
		return UploadConfig{}, err
	}
	// S3 will not assemble parts below five MiB, so a smaller size produces
	// uploads that pass every local check and then fail at completion.
	if partSize < 5*1024*1024 {
		return UploadConfig{}, errors.New("config: HIDEVIDEO_MULTIPART_PART_BYTES must be at least 5 MiB (S3's minimum part size)")
	}
	ttl, err := positiveInt(get("HIDEVIDEO_MULTIPART_URL_TTL_SEC"), defaultURLTTLSeconds, "HIDEVIDEO_MULTIPART_URL_TTL_SEC")
	if err != nil {
		return UploadConfig{}, err
	}
	maxVideo, err := positiveInt(get("HIDEVIDEO_MAX_VIDEO_SIZE_MB"), defaultMaxVideoMB, "HIDEVIDEO_MAX_VIDEO_SIZE_MB")
	if err != nil {
		return UploadConfig{}, err
	}
	maxImage, err := positiveInt(get("ADVERSARIAL_VIDEO_MAX_IMAGE_MB"), defaultMaxImageMB, "ADVERSARIAL_VIDEO_MAX_IMAGE_MB")
	if err != nil {
		return UploadConfig{}, err
	}
	incomplete, err := positiveInt(get("HIDEVIDEO_MAX_INCOMPLETE_UPLOADS_PER_USER"), defaultMaxIncomplete, "HIDEVIDEO_MAX_INCOMPLETE_UPLOADS_PER_USER")
	if err != nil {
		return UploadConfig{}, err
	}
	storage, err := positiveInt(get("ADVERSARIAL_VIDEO_MAX_STORAGE_MB"), defaultMaxStorageMB, "ADVERSARIAL_VIDEO_MAX_STORAGE_MB")
	if err != nil {
		return UploadConfig{}, err
	}

	return UploadConfig{
		PartSizeBytes:        partSize,
		URLTTL:               time.Duration(ttl) * time.Second,
		MaxVideoBytes:        maxVideo * 1024 * 1024,
		MaxImageBytes:        maxImage * 1024 * 1024,
		MaxIncompletePerUser: int(incomplete),
		MaxTotalStorageBytes: storage * 1024 * 1024,
		Retention:            defaultUploadRetentionH * time.Hour,
	}, nil
}

// Reconciler defaults, in seconds. A queued job is waiting on a cold start
// measured in seconds, so five minutes is already generous; a processing job
// may sit in one long pipeline step, so it gets much longer.
const (
	defaultReconcileInterval = 60
	defaultPendingTimeout    = 120
	defaultQueuedTimeout     = 300
	defaultProcessingTimeout = 1800
	// Five minutes, the same grace the queued sweep gives, because the failure
	// is the same one: a task the platform accepted and no container reported
	// on. A probe is cheap but it is not free, and re-asking for one that is
	// still running pays for a second container to reach the same verdict.
	defaultValidationTimeout = 300
	defaultReconcileBatch    = 25
)

func reconcilerConfig(get func(string) string) (ReconcilerConfig, error) {
	seconds := map[string]int64{}
	for name, fallback := range map[string]int64{
		"HIDEVIDEO_RECONCILE_INTERVAL_SEC":   defaultReconcileInterval,
		"HIDEVIDEO_RECONCILE_PENDING_SEC":    defaultPendingTimeout,
		"HIDEVIDEO_RECONCILE_QUEUED_SEC":     defaultQueuedTimeout,
		"HIDEVIDEO_RECONCILE_PROCESSING_SEC": defaultProcessingTimeout,
		// Absent from this map until now, which was not benign: a missing key
		// reads as the zero value, so ValidationTimeout was always 0 and the
		// cutoff `now.Add(-0)` matched every upload awaiting a verdict —
		// including one whose worker was still probing it. Up to Batch of them
		// were re-dispatched on every 60-second pass, forever, on a platform
		// billed by the second, and nothing logged anything. The variable also
		// could not be used to work around it, because it was read from a map
		// nothing ever wrote to.
		"HIDEVIDEO_RECONCILE_VALIDATION_SEC": defaultValidationTimeout,
		"HIDEVIDEO_RECONCILE_BATCH":          defaultReconcileBatch,
	} {
		value, err := positiveInt(get(name), fallback, name)
		if err != nil {
			return ReconcilerConfig{}, err
		}
		seconds[name] = value
	}

	return ReconcilerConfig{
		Interval:          time.Duration(seconds["HIDEVIDEO_RECONCILE_INTERVAL_SEC"]) * time.Second,
		PendingTimeout:    time.Duration(seconds["HIDEVIDEO_RECONCILE_PENDING_SEC"]) * time.Second,
		QueuedTimeout:     time.Duration(seconds["HIDEVIDEO_RECONCILE_QUEUED_SEC"]) * time.Second,
		ProcessingTimeout: time.Duration(seconds["HIDEVIDEO_RECONCILE_PROCESSING_SEC"]) * time.Second,
		ValidationTimeout: time.Duration(seconds["HIDEVIDEO_RECONCILE_VALIDATION_SEC"]) * time.Second,
		Batch:             int(seconds["HIDEVIDEO_RECONCILE_BATCH"]),
	}, nil
}

// hublaConfig reads the billing environment.
//
// Nothing here is fatal. Python builds these settings per request and answers
// 503 when they are wrong, which means a half-configured deployment looks
// healthy and drops payments until somebody reads a log; this reports the
// state instead and lets the caller refuse to serve the route, the same way an
// incomplete R2_* configuration refuses to serve direct upload.
func hublaConfig(get func(string) string) HublaConfig {
	cfg := HublaConfig{
		WebhookToken: get("HUBLA_WEBHOOK_TOKEN"),
		ProductPlans: map[string]string{},
		// Absent means shadow, and so does every value but an explicit "0" —
		// see HublaConfig.Shadow. A typo in this variable has to fail safe.
		Shadow: get("HIDEVIDEO_BILLING_SHADOW") != "0",
	}
	// Keyed by product id, as Python's dict is, so two variables carrying the
	// same id collapse into one entry and Configured() sees a mapping that is
	// short of the three it needs.
	for variable, slug := range hublaProducts {
		if productID := get(variable); productID != "" {
			cfg.ProductPlans[productID] = slug
		}
	}
	return cfg
}

func positiveInt(raw string, fallback int64, name string) (int64, error) {
	if raw == "" {
		return fallback, nil
	}
	value, err := strconv.ParseInt(raw, 10, 64)
	if err != nil || value <= 0 {
		return 0, fmt.Errorf("config: %s must be a positive integer", name)
	}
	return value, nil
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

// normalizeDatabaseAuthorityWhitespace repairs line wrapping introduced when
// a DSN is pasted through a dashboard or multiline shell input. It touches
// only the host/port after the final '@'; whitespace in credentials must stay
// percent-encoded and is deliberately not changed.
func normalizeDatabaseAuthorityWhitespace(raw string) string {
	schemeEnd := strings.Index(raw, "://")
	if schemeEnd < 0 {
		return raw
	}
	authorityStart := schemeEnd + 3
	if at := strings.LastIndex(raw[authorityStart:], "@"); at >= 0 {
		authorityStart += at + 1
	}
	authorityEnd := strings.IndexByte(raw[authorityStart:], '/')
	if authorityEnd < 0 {
		authorityEnd = len(raw)
	} else {
		authorityEnd += authorityStart
	}
	authority := strings.Map(func(r rune) rune {
		if r == ' ' || r == '\t' || r == '\r' || r == '\n' {
			return -1
		}
		return r
	}, raw[authorityStart:authorityEnd])
	return raw[:authorityStart] + authority + raw[authorityEnd:]
}

// routeSupabaseDatabaseURL lets a deployment keep the canonical direct DSN as
// its secret while routing runtime traffic through Supavisor's session pooler.
// The pooler needs both a different host and a tenant-qualified username. The
// password remains URL-escaped by net/url, and is never logged here.
func routeSupabaseDatabaseURL(raw, poolerHost string) (string, error) {
	if poolerHost == "" {
		return raw, nil
	}
	poolerHost = strings.ToLower(strings.TrimSpace(poolerHost))
	if strings.ContainsAny(poolerHost, "/:@?#") || !strings.HasSuffix(poolerHost, ".pooler.supabase.com") {
		return "", errors.New("config: HIDEVIDEO_SUPABASE_POOLER_HOST must be a Supabase pooler hostname")
	}

	parsed, err := url.Parse(raw)
	if err != nil {
		return "", errors.New("config: DATABASE_URL is not a valid URL")
	}
	host := strings.ToLower(parsed.Hostname())
	if strings.HasSuffix(host, ".pooler.supabase.com") {
		return raw, nil
	}

	parts := strings.Split(host, ".")
	if len(parts) != 4 || parts[0] != "db" || parts[2] != "supabase" || parts[3] != "co" {
		return raw, nil
	}
	projectRef := parts[1]
	if parsed.User == nil || parsed.User.Username() != "postgres" {
		return "", errors.New("config: direct Supabase DATABASE_URL must use the postgres user before pooler routing")
	}
	password, hasPassword := parsed.User.Password()
	if hasPassword {
		parsed.User = url.UserPassword("postgres."+projectRef, password)
	} else {
		parsed.User = url.User("postgres." + projectRef)
	}
	parsed.Host = poolerHost + ":5432"
	return parsed.String(), nil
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
	// Optional — it falls back to R2_ENDPOINT_URL, which is checked above — but
	// when it is set it is the address that ends up inside a signed URL, so a
	// local process must not be able to hand a browser one pointing at
	// production.
	if publicEndpoint := get("R2_PUBLIC_ENDPOINT_URL"); publicEndpoint != "" {
		if err := requireLocalURL("R2_PUBLIC_ENDPOINT_URL", publicEndpoint, localObjectHosts); err != nil {
			return err
		}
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
		return errors.New("config: DATABASE_URL is not a valid URL")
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

// allowedOrigins parses ADVERSARIAL_VIDEO_ALLOWED_ORIGINS into normalised
// scheme://host entries.
//
// Normalising here rather than at each comparison means the two call sites
// compare like with like without either of them knowing the rules: the scheme
// and host are lowercased, a trailing slash and any path, query or fragment are
// dropped, and a default port written out explicitly ("https://x:443") is
// reduced to the form a browser actually sends.
//
// A port that is not the scheme's default is kept, because it is part of the
// origin — https://example.com and https://example.com:8443 are different
// origins to a browser and must be to us.
func allowedOrigins(value string) ([]string, error) {
	var out []string
	for _, item := range splitList(value) {
		normalised, err := NormalizeOrigin(item)
		if err != nil {
			return nil, fmt.Errorf("config: ADVERSARIAL_VIDEO_ALLOWED_ORIGINS: %w", err)
		}
		out = append(out, normalised)
	}
	return out, nil
}

// NormalizeOrigin reduces an origin to the form a browser sends in an Origin
// header: a lowercased scheme and host, an explicit port only when it is not the
// scheme's default, and nothing else.
//
// Exported because the comparison happens in httpapi, against a header, and the
// header has to be reduced by exactly the same rules as the configured value.
func NormalizeOrigin(value string) (string, error) {
	trimmed := strings.TrimSpace(value)
	if trimmed == "" {
		return "", errors.New("an origin cannot be empty")
	}
	parsed, err := url.Parse(trimmed)
	if err != nil {
		return "", fmt.Errorf("%q is not a URL: %w", value, err)
	}
	scheme := strings.ToLower(parsed.Scheme)
	if scheme != "http" && scheme != "https" {
		return "", fmt.Errorf("%q needs an http or https scheme", value)
	}
	host := strings.ToLower(parsed.Hostname())
	if host == "" {
		return "", fmt.Errorf("%q names no host", value)
	}
	port := parsed.Port()
	if (scheme == "https" && port == "443") || (scheme == "http" && port == "80") {
		port = ""
	}
	if port != "" {
		return scheme + "://" + host + ":" + port, nil
	}
	return scheme + "://" + host, nil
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
