// Package authcrypto reimplements the Python auth primitives from
// backend/auth/{security,totp}.py byte-for-byte.
//
// This exists so the Go control plane can be introduced without a data
// migration: it must verify password hashes that Python already wrote, and
// mint session tokens that the still-running Python app accepts (and vice
// versa) for as long as both serve traffic during the strangler cutover. Any
// divergence here logs every user out and locks anyone with 2FA out of their
// account, so every function is pinned by golden vectors emitted from the
// Python implementation (see testdata/generate.py).
package authcrypto

import (
	"crypto/hmac"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"strconv"
	"strings"
)

// Python: _PBKDF2_ITERATIONS / _PBKDF2_DKLEN / _SALT_BYTES in
// backend/auth/security.py. Only used when hashing a *new* password;
// verification honours whatever the stored encoding says, exactly as the
// Python verifier does (it passes dklen=len(expected)).
const (
	pbkdf2Iterations = 200_000
	pbkdf2KeyLen     = 32
	pbkdf2SaltBytes  = 16
	pbkdf2Scheme     = "pbkdf2"
)

var (
	// ErrMalformedHash means the stored value is not a hash this code
	// understands. Callers must treat it as "authentication failed", never as
	// a reason to skip the password check.
	ErrMalformedHash = errors.New("authcrypto: malformed password hash")
)

// HashPassword produces the same encoding Python writes:
//
//	pbkdf2$<iterations>$<std-b64 salt>$<std-b64 derived key>
//
// Note this is *standard* base64 with padding, not the URL-safe unpadded
// alphabet used for tokens — mixing them up is the obvious way to get this
// wrong.
func HashPassword(password string, salt []byte) (string, error) {
	dk, err := pbkdf2.Key(sha256.New, password, salt, pbkdf2Iterations, pbkdf2KeyLen)
	if err != nil {
		return "", err
	}
	return strings.Join([]string{
		pbkdf2Scheme,
		strconv.Itoa(pbkdf2Iterations),
		base64.StdEncoding.EncodeToString(salt),
		base64.StdEncoding.EncodeToString(dk),
	}, "$"), nil
}

// HashNewPassword hashes a password with a fresh random salt.
//
// The salt is generated here rather than by the caller so there is exactly one
// place that decides how much entropy a new password record gets; HashPassword
// keeps taking an explicit salt only so the golden vectors can pin the output.
func HashNewPassword(password string) (string, error) {
	salt := make([]byte, pbkdf2SaltBytes)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	return HashPassword(password, salt)
}

// VerifyPassword checks a password against a stored encoding in constant time.
//
// Mirrors backend/auth/security.py::verify_password, including its tolerance:
// a hash that fails to parse returns false rather than raising, and the
// derived-key length is taken from the stored hash instead of the constant, so
// an older record with a different dklen still verifies.
func VerifyPassword(password, encoded string) bool {
	salt, expected, iterations, err := parseEncodedHash(encoded)
	if err != nil {
		return false
	}
	dk, err := pbkdf2.Key(sha256.New, password, salt, iterations, len(expected))
	if err != nil {
		// Fail closed: an unusable stored parameter is never a reason to
		// treat the password as correct.
		return false
	}
	return hmac.Equal(dk, expected)
}

func parseEncodedHash(encoded string) (salt, expected []byte, iterations int, err error) {
	// Python does encoded.split("$") and unpacks exactly four values, so any
	// other count is a parse failure.
	parts := strings.Split(encoded, "$")
	if len(parts) != 4 {
		return nil, nil, 0, ErrMalformedHash
	}
	if parts[0] != pbkdf2Scheme {
		return nil, nil, 0, ErrMalformedHash
	}
	iterations, err = strconv.Atoi(parts[1])
	if err != nil || iterations <= 0 {
		return nil, nil, 0, ErrMalformedHash
	}
	salt, err = base64.StdEncoding.DecodeString(parts[2])
	if err != nil {
		return nil, nil, 0, ErrMalformedHash
	}
	expected, err = base64.StdEncoding.DecodeString(parts[3])
	if err != nil || len(expected) == 0 {
		return nil, nil, 0, ErrMalformedHash
	}
	return salt, expected, iterations, nil
}
