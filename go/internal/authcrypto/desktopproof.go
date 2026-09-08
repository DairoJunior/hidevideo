package authcrypto

import (
	"crypto/ed25519"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"regexp"
	"strings"
)

// The proofs the desktop pairing flow is built on.
//
// Every value here is compared against, or verified with, something an
// installed client produced — so each one has to be byte-identical to what
// backend/auth/desktop_pairing.py produces. There are clients in the field
// holding Ed25519 keys and refresh tokens minted by the Python implementation;
// a single differing byte in a signed message locks them all out at once, and
// they cannot be told to upgrade first.
//
// The signed messages are versioned (`…-v1`), which is what would let the two
// implementations diverge deliberately later. Until then they must not diverge
// at all.

var (
	// ErrInvalidBase64URL is Python's ValueError("invalid_base64url").
	ErrInvalidBase64URL = errors.New("authcrypto: not unpadded base64url")
	// ErrInvalidLength is Python's ValueError("invalid_length").
	ErrInvalidLength = errors.New("authcrypto: wrong decoded length")
	// ErrInvalidProof means an Ed25519 signature did not verify.
	ErrInvalidProof = errors.New("authcrypto: signature did not verify")
	// ErrNotASCII mirrors Python's verifier.encode("ascii") raising, which is a
	// ValueError and so reaches the client as the same 400 as everything else.
	ErrNotASCII = errors.New("authcrypto: value is not ASCII")
)

// b64urlStrict is Python's _B64URL_RE. The alphabet matters: a padded value, or
// one using the standard `+`/`/` alphabet, is refused outright rather than
// coerced. `b64urlDecode` in token.go deliberately tolerates padding because a
// JWT segment may carry it; this must not, because it is a client's proof and
// accepting two encodings of the same bytes would let one be substituted for
// the other.
var b64urlStrict = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)

// Hash is Python's desktop_pairing._hash: lowercase sha256 hex of the UTF-8
// bytes. It is what `code_hash`, `state_hash` and `refresh_token_hash` hold.
//
// Deliberately not RevocationKey, which returns "" for "" as a guard against
// hashing an absent token id. Python's _hash("") is the hash of the empty
// string, and a state_hash comparison has to agree with it.
func Hash(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hexLower(sum[:])
}

// B64URLEncode is `base64.urlsafe_b64encode(...).rstrip(b"=")`.
func B64URLEncode(data []byte) string {
	return base64.RawURLEncoding.EncodeToString(data)
}

// B64URLDecode is Python's _b64url_decode, including its two distinct errors.
// A non-positive expectedLength skips the length check.
func B64URLDecode(value string, expectedLength int) ([]byte, error) {
	if value == "" || !b64urlStrict.MatchString(value) {
		return nil, ErrInvalidBase64URL
	}
	decoded, err := base64.RawURLEncoding.DecodeString(value)
	if err != nil {
		return nil, ErrInvalidBase64URL
	}
	if expectedLength > 0 && len(decoded) != expectedLength {
		return nil, ErrInvalidLength
	}
	return decoded, nil
}

// TokenURLSafe32 is `secrets.token_urlsafe(32)`: 32 random bytes rendered as
// unpadded base64url, which is always 43 characters. The desktop client's
// loopback listener refuses anything shorter than 40, so the length is part of
// the contract rather than an implementation detail.
func TokenURLSafe32() (string, error) {
	buf := make([]byte, 32)
	if _, err := rand.Read(buf); err != nil {
		return "", fmt.Errorf("authcrypto: random: %w", err)
	}
	return B64URLEncode(buf), nil
}

// --- the signed messages --------------------------------------------------

// ExchangeMessage is what the client signs to prove it holds the private key
// whose public half was registered at authorization time.
//
// LF separators and no trailing newline. Written as a single concatenation
// rather than assembled with a joiner so the shape is visible and cannot drift.
func ExchangeMessage(code, nonce, callbackURI string) []byte {
	return []byte("hidevideo-desktop-exchange-v1\n" +
		Hash(code) + "\n" +
		nonce + "\n" +
		callbackURI)
}

// RefreshMessage is the equivalent proof on a refresh, binding the presented
// token to the session it belongs to.
func RefreshMessage(refreshToken, sessionID string) []byte {
	return []byte("hidevideo-desktop-refresh-v1\n" +
		Hash(refreshToken) + "\n" +
		sessionID)
}

// DesktopNonce derives the challenge a client signs over.
//
// Deterministic rather than random, and never stored: it is an HMAC over the
// authorization's identity, so asking for it twice yields the same value and
// there is no nonce table to keep. That is safe because single use is enforced
// by consuming the authorization row, not by the nonce.
//
// `authorizationID` must be the lowercase hyphenated UUID form — Python
// interpolates `str(row["id"])`, and any other rendering silently changes the
// nonce and therefore every signature over it.
func DesktopNonce(secret []byte, authorizationID, codeHash string) string {
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte("desktop-nonce-v1:" + authorizationID + ":" + codeHash))
	return B64URLEncode(mac.Sum(nil))
}

// PKCEChallenge recomputes the S256 challenge from a verifier.
//
// The hash is over the *verifier string's bytes*, not over anything it decodes
// to — the client does `sha256(verifier.encode("ascii"))` on the 43-character
// token, and hashing the decoded 32 bytes instead would produce a plausible
// value that never matches.
func PKCEChallenge(verifier string) (string, error) {
	for i := 0; i < len(verifier); i++ {
		if verifier[i] > 0x7F {
			// Python's .encode("ascii") raises here, which is a ValueError and
			// so becomes the same 400 as any other bad input.
			return "", ErrNotASCII
		}
	}
	sum := sha256.Sum256([]byte(verifier))
	return B64URLEncode(sum[:]), nil
}

// VerifyEd25519 checks a client's signature over one of the messages above.
//
// Both inputs arrive as unpadded base64url from the client and are decoded
// strictly, so a malformed key and a bad signature are one outcome: there is
// nothing a caller can usefully do differently, and distinguishing them tells
// an attacker which half they got wrong.
func VerifyEd25519(publicKeyB64, signatureB64 string, message []byte) error {
	key, err := B64URLDecode(publicKeyB64, ed25519.PublicKeySize)
	if err != nil {
		return ErrInvalidProof
	}
	signature, err := B64URLDecode(signatureB64, ed25519.SignatureSize)
	if err != nil {
		return ErrInvalidProof
	}
	if !ed25519.Verify(ed25519.PublicKey(key), message, signature) {
		return ErrInvalidProof
	}
	return nil
}

// CollapseWhitespace is `" ".join(name.split())`: runs of any whitespace become
// a single space and the ends are trimmed. The *collapsed* form is what gets
// stored and later echoed back in the session list, so it has to be computed
// before the length is checked rather than after.
func CollapseWhitespace(value string) string {
	return strings.Join(strings.Fields(value), " ")
}
