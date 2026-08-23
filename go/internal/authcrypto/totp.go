package authcrypto

import (
	"crypto/hmac"
	"crypto/sha1"
	"crypto/subtle"
	"encoding/base32"
	"encoding/binary"
	"strings"
)

// TOTP parameters from backend/auth/totp.py. SHA-1 is not a choice this code
// gets to make: it is what RFC 6238 authenticators (Google Authenticator,
// Authy, 1Password) implement, and the secrets already enrolled by users are
// bound to it.
const (
	totpDigits      = 6
	totpPeriod      = 60 / 2 // 30s, written as Python's _PERIOD
	totpValidWindow = 1      // accept one step either side for clock drift
)

// HOTP computes the RFC 4226 code for a counter value.
//
// secretB32 is the base32 secret as stored (authenticator secrets are
// conventionally unpadded); padding is restored before decoding, matching
// Python's `secret_b32.upper() + padding`.
func HOTP(secretB32 string, counter uint64) (string, error) {
	key, err := decodeBase32Secret(secretB32)
	if err != nil {
		return "", err
	}

	var msg [8]byte
	binary.BigEndian.PutUint64(msg[:], counter)

	mac := hmac.New(sha1.New, key)
	mac.Write(msg[:])
	digest := mac.Sum(nil)

	// Dynamic truncation: low nibble of the last byte selects the offset.
	offset := digest[len(digest)-1] & 0x0f
	code := binary.BigEndian.Uint32(digest[offset:offset+4]) & 0x7fffffff
	code %= pow10(totpDigits)

	return zeroPad(code, totpDigits), nil
}

// VerifyTOTP checks a submitted code against the drift window, in constant
// time per candidate.
//
// Mirrors Python's input handling: strip surrounding whitespace, drop inner
// spaces (authenticator apps display "123 456"), and reject anything that is
// not exactly six digits before doing any crypto.
func VerifyTOTP(secretB32, code string, unixSeconds int64) bool {
	if secretB32 == "" || code == "" {
		return false
	}
	code = strings.ReplaceAll(strings.TrimSpace(code), " ", "")
	if len(code) != totpDigits || !allDigits(code) {
		return false
	}

	counter := unixSeconds / totpPeriod
	matched := false
	for offset := int64(-totpValidWindow); offset <= totpValidWindow; offset++ {
		candidateCounter := counter + offset
		if candidateCounter < 0 {
			continue
		}
		candidate, err := HOTP(secretB32, uint64(candidateCounter))
		if err != nil {
			return false
		}
		// Keep comparing every candidate rather than breaking early, so the
		// running time does not reveal which step matched.
		if subtle.ConstantTimeCompare([]byte(candidate), []byte(code)) == 1 {
			matched = true
		}
	}
	return matched
}

func decodeBase32Secret(secretB32 string) ([]byte, error) {
	s := strings.ToUpper(strings.TrimSpace(secretB32))
	if pad := len(s) % 8; pad != 0 {
		s += strings.Repeat("=", 8-pad)
	}
	return base32.StdEncoding.DecodeString(s)
}

func allDigits(s string) bool {
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

func pow10(n int) uint32 {
	out := uint32(1)
	for range n {
		out *= 10
	}
	return out
}

func zeroPad(value uint32, width int) string {
	digits := make([]byte, width)
	for i := width - 1; i >= 0; i-- {
		digits[i] = byte('0' + value%10)
		value /= 10
	}
	return string(digits)
}
