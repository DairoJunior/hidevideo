package authcrypto

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"strings"
	"time"
)

// Errors returned by DecodeToken. They are distinguished so the caller can log
// *why* a cookie was rejected, but all of them mean "not authenticated" — none
// should ever be treated as a soft failure.
var (
	ErrTokenMalformed = errors.New("authcrypto: token is not three segments")
	ErrTokenSignature = errors.New("authcrypto: token signature mismatch")
	ErrTokenPayload   = errors.New("authcrypto: token payload is not valid JSON")
	ErrTokenExpired   = errors.New("authcrypto: token has expired")
)

// Claims mirrors the payload built in backend/auth/security.py::create_token.
//
// Field order is load-bearing. Python builds the payload as a dict literal and
// serialises it with json.dumps(separators=(",", ":")) and sort_keys left at
// its default of False, so the JSON preserves insertion order. Go's
// encoding/json emits struct fields in declaration order, so keeping these
// declared in Python's insertion order is what makes the two produce
// byte-identical tokens for identical input.
//
// DesktopSessionID is omitempty because Python only adds the key when a
// session id was passed; emitting it as null would change the signature.
type Claims struct {
	Subject          string `json:"sub"`
	Username         string `json:"username"`
	Role             string `json:"role"`
	IssuedAt         int64  `json:"iat"`
	ExpiresAt        int64  `json:"exp"`
	ClientType       string `json:"client_type"`
	TokenID          string `json:"jti"`
	DesktopSessionID string `json:"desktop_session_id,omitempty"`
}

// IsAdmin reports the same role check the Python side applies.
func (c Claims) IsAdmin() bool { return c.Role == "admin" }

// header is the fixed JWT header Python emits. Declared as a literal string
// rather than marshalled from a map because Go randomises map iteration order
// and the two-key ordering ({"alg","typ"}) has to be stable.
const jwtHeaderJSON = `{"alg":"HS256","typ":"JWT"}`

// EncodeToken signs claims into the compact token format Python produces.
//
// The caller supplies IssuedAt/ExpiresAt/TokenID so this stays deterministic
// and testable; the HTTP layer is where clock and random id belong.
func EncodeToken(claims Claims, secret []byte) (string, error) {
	payload, err := json.Marshal(claims)
	if err != nil {
		return "", err
	}
	signingInput := b64urlEncode([]byte(jwtHeaderJSON)) + "." + b64urlEncode(payload)
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(signingInput))
	return signingInput + "." + b64urlEncode(mac.Sum(nil)), nil
}

// DecodeToken verifies the signature and expiry and returns the claims.
//
// Deliberately does *not* consult the revocation list: that needs a database
// round-trip, and keeping it out keeps this package free of I/O. The caller
// must check revocation by jti — see backend/auth/token_denylist.py, which
// looks up sha256(jti) in the sessions table. Skipping that check would let a
// logged-out cookie keep working.
func DecodeToken(token string, secret []byte, now time.Time) (Claims, error) {
	var claims Claims

	segments := strings.Split(token, ".")
	if len(segments) != 3 {
		return claims, ErrTokenMalformed
	}
	signingInput := segments[0] + "." + segments[1]

	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(signingInput))
	expected := mac.Sum(nil)

	actual, err := b64urlDecode(segments[2])
	if err != nil {
		return claims, ErrTokenSignature
	}
	if !hmac.Equal(expected, actual) {
		return claims, ErrTokenSignature
	}

	raw, err := b64urlDecode(segments[1])
	if err != nil {
		return claims, ErrTokenPayload
	}
	if err := json.Unmarshal(raw, &claims); err != nil {
		return claims, ErrTokenPayload
	}

	// Python compares int(payload["exp"]) < int(time.time()), i.e. a token is
	// still valid in the second it expires. Match that boundary exactly.
	if claims.ExpiresAt < now.Unix() {
		return claims, ErrTokenExpired
	}
	return claims, nil
}

// RevocationKey is the lookup key for the sessions table: Python stores
// sha256(jti) as lowercase hex in sessions.token_hash.
func RevocationKey(tokenID string) string {
	if tokenID == "" {
		return ""
	}
	sum := sha256.Sum256([]byte(tokenID))
	return hexLower(sum[:])
}

func b64urlEncode(data []byte) string {
	return base64.RawURLEncoding.EncodeToString(data)
}

func b64urlDecode(s string) ([]byte, error) {
	// Python re-pads before decoding; Go's Raw* encoding expects no padding,
	// so tolerate both rather than rejecting a padded segment.
	return base64.RawURLEncoding.DecodeString(strings.TrimRight(s, "="))
}

const hexDigits = "0123456789abcdef"

func hexLower(data []byte) string {
	out := make([]byte, len(data)*2)
	for i, b := range data {
		out[i*2] = hexDigits[b>>4]
		out[i*2+1] = hexDigits[b&0x0f]
	}
	return string(out)
}
