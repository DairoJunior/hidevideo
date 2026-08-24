package authcrypto

import (
	"crypto/rand"
	"encoding/base32"
	"strconv"
	"strings"
)

// totpSecretBytes matches backend/auth/totp.py::generate_secret — 160 bits, the
// size RFC 4226 recommends for an HMAC-SHA1 secret.
const totpSecretBytes = 20

// GenerateTOTPSecret returns a fresh base32 secret without padding, the form
// authenticator apps expect and the form Python stores.
func GenerateTOTPSecret() (string, error) {
	raw := make([]byte, totpSecretBytes)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	return strings.TrimRight(base32.StdEncoding.EncodeToString(raw), "="), nil
}

// TOTPIssuer is the label authenticator apps display. Changing it would make
// every already-enrolled entry look like it belongs to a different account, so
// it stays pinned to what backend/auth/totp.py uses.
const TOTPIssuer = "AdvVideoTool"

// ProvisioningURI builds the otpauth:// URI that gets rendered as a QR code.
//
// Escaping follows Python's urllib.parse.quote defaults (safe="/"), not Go's
// url.QueryEscape, which encodes a space as "+" and would produce a different
// label for a username containing one.
func ProvisioningURI(secretB32, username string) string {
	label := pyQuote(TOTPIssuer + ":" + username)
	return "otpauth://totp/" + label +
		"?secret=" + secretB32 +
		"&issuer=" + pyQuote(TOTPIssuer) +
		"&digits=" + strconv.Itoa(totpDigits) +
		"&period=" + strconv.Itoa(totpPeriod)
}

// pyQuote percent-encodes like urllib.parse.quote with its default safe="/".
func pyQuote(s string) string {
	var b strings.Builder
	for i := range len(s) {
		c := s[i]
		switch {
		case c >= 'a' && c <= 'z', c >= 'A' && c <= 'Z', c >= '0' && c <= '9',
			c == '_', c == '.', c == '-', c == '~', c == '/':
			b.WriteByte(c)
		default:
			b.WriteByte('%')
			b.WriteByte(hexUpper[c>>4])
			b.WriteByte(hexUpper[c&0x0f])
		}
	}
	return b.String()
}

const hexUpper = "0123456789ABCDEF"
