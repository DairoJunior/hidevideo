package httpapi

import (
	"crypto/subtle"
	"net/http"
	"strings"
)

// EdgeAuthHeader carries the secret the Cloudflare Worker injects on every
// request it proxies. Named here rather than written twice so the middleware and
// its test cannot drift; deploy/cloudflare/worker.js holds the other half and
// tests/test_cloudflare_edge.py holds the two together.
const EdgeAuthHeader = "X-HideVideo-Edge-Auth"

// edgeAuthExemptPrefixes are the paths the edge does not publish, and which
// therefore cannot be asked to carry an edge header.
//
// Both are reached by something that does not traverse Cloudflare. The worker
// callbacks arrive from Beam at the Fly hostname — HIDEVIDEO_API_BASE_URL — and
// keep config.InternalToken as their control. The health checks are Fly's own,
// against the machine, and a probe that started failing on a missing header
// would take the app out of the load balancer at the moment the Worker was
// misconfigured, turning a header mistake into an outage.
var edgeAuthExemptPrefixes = []string{"/internal/", "/health/"}

// withEdgeAuth refuses requests to the published API surface that did not come
// through the edge.
//
// The Fly hostname answers the internet, so everything configured at Cloudflare
// — the rate limit on the login POST, the Managed Ruleset, the custom rules — is
// bypassed by addressing the origin directly. This is what makes that bypass
// cost a secret.
//
// Disabled when no token is configured. That is the pre-existing behaviour and
// the local stack's: nothing sits in front of compose, so a stack that demanded
// the header would refuse every request. It fails *open* for that reason, which
// is the deliberate asymmetry against requireInternalToken's fail-closed — that
// one guards a write path into job state, this one restores a defence in depth
// that is absent by default anyway.
func (s *Server) withEdgeAuth(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.cfg.EdgeAuthToken == "" {
			next.ServeHTTP(w, r)
			return
		}
		for _, prefix := range edgeAuthExemptPrefixes {
			if strings.HasPrefix(r.URL.Path, prefix) {
				next.ServeHTTP(w, r)
				return
			}
		}

		presented := r.Header.Get(EdgeAuthHeader)
		// Constant-time compare, for the same reason the worker token uses one.
		if subtle.ConstantTimeCompare([]byte(presented), []byte(s.cfg.EdgeAuthToken)) != 1 {
			// 403 and not 401: there is no credential the caller could be invited
			// to present, because the only thing that legitimately holds this
			// header is the Worker.
			writeError(w, http.StatusForbidden, "edge_required",
				"This API is served through the public edge.")
			return
		}
		next.ServeHTTP(w, r)
	})
}
