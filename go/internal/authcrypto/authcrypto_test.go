package authcrypto

import (
	"encoding/base64"
	"encoding/json"
	"os"
	"testing"
	"time"
)

// vectors mirrors testdata/vectors.json, which is emitted from the Python
// implementation. If a field here stops lining up with that file, regenerate
// the fixture rather than loosening the test — Python is authoritative.
type vectors struct {
	SecretKey string `json:"secret_key"`
	PBKDF2    struct {
		Iterations int `json:"iterations"`
		DKLen      int `json:"dklen"`
		Cases      []struct {
			Password string `json:"password"`
			Encoded  string `json:"encoded"`
		} `json:"cases"`
		WrongPasswords []string `json:"wrong_passwords"`
		Malformed      []string `json:"malformed"`
	} `json:"pbkdf2"`
	Tokens struct {
		TTLSeconds int `json:"ttl_seconds"`
		Cases      []struct {
			Token      string `json:"token"`
			Payload    Claims `json:"payload"`
			HeaderB64  string `json:"header_b64"`
			PayloadB64 string `json:"payload_b64"`
		} `json:"cases"`
		Invalid []struct {
			Token string `json:"token"`
			Why   string `json:"why"`
		} `json:"invalid"`
		Expired string `json:"expired"`
	} `json:"tokens"`
	TOTP struct {
		Digits      int `json:"digits"`
		Period      int `json:"period"`
		ValidWindow int `json:"valid_window"`
		Cases       []struct {
			Secret  string `json:"secret"`
			Unix    int64  `json:"unix"`
			Counter uint64 `json:"counter"`
			Code    string `json:"code"`
		} `json:"cases"`
		Provisioning []struct {
			Username string `json:"username"`
			Secret   string `json:"secret"`
			URI      string `json:"uri"`
		} `json:"provisioning"`
	} `json:"totp"`
	Fernet struct {
		Key   string `json:"key"`
		Cases []struct {
			Plaintext string `json:"plaintext"`
			Token     string `json:"token"`
		} `json:"cases"`
		Malformed []struct {
			Token string `json:"token"`
			Why   string `json:"why"`
		} `json:"malformed"`
	} `json:"fernet"`
}

func load(t *testing.T) vectors {
	t.Helper()
	raw, err := os.ReadFile("testdata/vectors.json")
	if err != nil {
		t.Fatalf("read vectors: %v", err)
	}
	var v vectors
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatalf("parse vectors: %v", err)
	}
	return v
}

// The constants in this package must not drift from the ones Python used to
// build the fixture; if they do, every other assertion here is meaningless.
func TestParametersMatchPython(t *testing.T) {
	v := load(t)
	if v.PBKDF2.Iterations != pbkdf2Iterations {
		t.Errorf("iterations: python %d, go %d", v.PBKDF2.Iterations, pbkdf2Iterations)
	}
	if v.PBKDF2.DKLen != pbkdf2KeyLen {
		t.Errorf("dklen: python %d, go %d", v.PBKDF2.DKLen, pbkdf2KeyLen)
	}
	if v.TOTP.Digits != totpDigits {
		t.Errorf("totp digits: python %d, go %d", v.TOTP.Digits, totpDigits)
	}
	if v.TOTP.Period != totpPeriod {
		t.Errorf("totp period: python %d, go %d", v.TOTP.Period, totpPeriod)
	}
	if v.TOTP.ValidWindow != totpValidWindow {
		t.Errorf("totp window: python %d, go %d", v.TOTP.ValidWindow, totpValidWindow)
	}
}

// The cutover-critical direction: hashes Python already wrote for real users
// must verify in Go.
func TestVerifyPythonPasswordHashes(t *testing.T) {
	v := load(t)
	if len(v.PBKDF2.Cases) == 0 {
		t.Fatal("no password vectors")
	}
	for _, c := range v.PBKDF2.Cases {
		if !VerifyPassword(c.Password, c.Encoded) {
			t.Errorf("failed to verify python hash for password %q", c.Password)
		}
	}
}

func TestRejectWrongPasswords(t *testing.T) {
	v := load(t)
	encoded := v.PBKDF2.Cases[0].Encoded
	for _, wrong := range v.PBKDF2.WrongPasswords {
		if VerifyPassword(wrong, encoded) {
			t.Errorf("wrong password %q was accepted", wrong)
		}
	}
}

// A hash we cannot parse must fail closed, and must not panic — a malformed
// row in the users table should deny access, never crash the API.
func TestRejectMalformedHashes(t *testing.T) {
	v := load(t)
	for _, bad := range v.PBKDF2.Malformed {
		if VerifyPassword("anything", bad) {
			t.Errorf("malformed hash %q was accepted", bad)
		}
	}
}

// Go-produced hashes must be readable by the same verifier, and must carry the
// encoding Python expects (standard padded base64, four $-separated fields).
func TestGoHashRoundTripsAndMatchesPythonEncoding(t *testing.T) {
	salt := []byte("0123456789abcdef")
	encoded, err := HashPassword("hunter2", salt)
	if err != nil {
		t.Fatalf("hash: %v", err)
	}

	if !VerifyPassword("hunter2", encoded) {
		t.Fatal("go hash did not verify with go verifier")
	}
	if VerifyPassword("hunter3", encoded) {
		t.Fatal("go verifier accepted the wrong password")
	}

	saltField := base64.StdEncoding.EncodeToString(salt)
	want := "pbkdf2$200000$" + saltField + "$"
	if len(encoded) <= len(want) || encoded[:len(want)] != want {
		t.Errorf("unexpected encoding prefix:\n got %q\nwant prefix %q", encoded, want)
	}
}

// Session cookies minted by Python must decode in Go — this is what keeps
// people logged in across the cutover.
func TestDecodePythonTokens(t *testing.T) {
	v := load(t)
	secret := []byte(v.SecretKey)
	// Fixed instant inside every vector's validity window.
	now := time.Unix(v.Tokens.Cases[0].Payload.IssuedAt, 0)

	for _, c := range v.Tokens.Cases {
		claims, err := DecodeToken(c.Token, secret, now)
		if err != nil {
			t.Fatalf("decode python token: %v", err)
		}
		if claims != c.Payload {
			t.Errorf("claims mismatch:\n got %+v\nwant %+v", claims, c.Payload)
		}
	}
}

// The reverse direction: Go must emit the exact bytes Python would for the
// same claims. This is what makes the two interchangeable rather than merely
// mutually readable, and it is where a key-order or separator difference in
// the JSON encoding would surface.
func TestEncodeMatchesPythonByteForByte(t *testing.T) {
	v := load(t)
	secret := []byte(v.SecretKey)

	for _, c := range v.Tokens.Cases {
		got, err := EncodeToken(c.Payload, secret)
		if err != nil {
			t.Fatalf("encode: %v", err)
		}
		if got != c.Token {
			t.Errorf("token bytes differ from python\n got %s\nwant %s", got, c.Token)
			continue
		}
		if b64urlEncode([]byte(jwtHeaderJSON)) != c.HeaderB64 {
			t.Errorf("header segment differs: got %s want %s",
				b64urlEncode([]byte(jwtHeaderJSON)), c.HeaderB64)
		}
	}
}

func TestRejectInvalidTokens(t *testing.T) {
	v := load(t)
	secret := []byte(v.SecretKey)
	now := time.Unix(v.Tokens.Cases[0].Payload.IssuedAt, 0)

	for _, bad := range v.Tokens.Invalid {
		if _, err := DecodeToken(bad.Token, secret, now); err == nil {
			t.Errorf("accepted invalid token (%s): %q", bad.Why, bad.Token)
		}
	}
}

func TestRejectExpiredTokenAndWrongSecret(t *testing.T) {
	v := load(t)
	secret := []byte(v.SecretKey)

	if _, err := DecodeToken(v.Tokens.Expired, secret, time.Now()); err != ErrTokenExpired {
		t.Errorf("expired token: got %v, want ErrTokenExpired", err)
	}

	good := v.Tokens.Cases[0]
	now := time.Unix(good.Payload.IssuedAt, 0)
	if _, err := DecodeToken(good.Token, []byte("a-different-secret"), now); err != ErrTokenSignature {
		t.Errorf("wrong secret: got %v, want ErrTokenSignature", err)
	}
}

// Python treats a token as valid in the very second it expires
// (exp < now, not exp <= now); an off-by-one here would cut sessions a second
// short or let them run a second long.
func TestExpiryBoundaryMatchesPython(t *testing.T) {
	v := load(t)
	secret := []byte(v.SecretKey)
	c := v.Tokens.Cases[0]
	exp := c.Payload.ExpiresAt

	if _, err := DecodeToken(c.Token, secret, time.Unix(exp, 0)); err != nil {
		t.Errorf("token should still be valid at exp: %v", err)
	}
	if _, err := DecodeToken(c.Token, secret, time.Unix(exp+1, 0)); err != ErrTokenExpired {
		t.Errorf("token should be expired at exp+1: got %v", err)
	}
}

// sessions.token_hash is sha256(jti) hex — the key the revocation check needs.
func TestRevocationKeyMatchesPythonTokenHash(t *testing.T) {
	// sha256("") is well known; use a fixed jti so the expectation is checkable
	// by hand: printf 'abc' | shasum -a 256
	if got := RevocationKey("abc"); got != "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" {
		t.Errorf("revocation key for %q: got %s", "abc", got)
	}
	if got := RevocationKey(""); got != "" {
		t.Errorf("empty jti should yield empty key, got %q", got)
	}
}

func TestHOTPMatchesPython(t *testing.T) {
	v := load(t)
	if len(v.TOTP.Cases) == 0 {
		t.Fatal("no totp vectors")
	}
	for _, c := range v.TOTP.Cases {
		got, err := HOTP(c.Secret, c.Counter)
		if err != nil {
			t.Fatalf("hotp(%s, %d): %v", c.Secret, c.Counter, err)
		}
		if got != c.Code {
			t.Errorf("hotp(%s, %d): got %s want %s", c.Secret, c.Counter, got, c.Code)
		}
	}
}

func TestVerifyTOTPAcceptsWindowAndRejectsOutside(t *testing.T) {
	v := load(t)
	c := v.TOTP.Cases[len(v.TOTP.Cases)-1]

	// The code for this counter is accepted at its own step and one step
	// either side, matching Python's _VALID_WINDOW of 1.
	for _, offset := range []int64{-totpPeriod, 0, totpPeriod} {
		when := int64(c.Counter)*totpPeriod + offset
		if !VerifyTOTP(c.Secret, c.Code, when) {
			t.Errorf("code rejected at offset %ds inside the drift window", offset)
		}
	}
	// Two steps away must be refused.
	for _, offset := range []int64{-2 * totpPeriod, 2 * totpPeriod} {
		when := int64(c.Counter)*totpPeriod + offset
		if VerifyTOTP(c.Secret, c.Code, when) {
			t.Errorf("code accepted at offset %ds outside the drift window", offset)
		}
	}
}

func TestVerifyTOTPInputHandling(t *testing.T) {
	v := load(t)
	c := v.TOTP.Cases[len(v.TOTP.Cases)-1]
	at := int64(c.Counter) * totpPeriod

	// Authenticator apps render codes as "123 456"; Python strips the space.
	spaced := c.Code[:3] + " " + c.Code[3:]
	if !VerifyTOTP(c.Secret, spaced, at) {
		t.Error("spaced code should be accepted")
	}
	if !VerifyTOTP(c.Secret, "  "+c.Code+"  ", at) {
		t.Error("surrounding whitespace should be tolerated")
	}
	for _, bad := range []string{"", "12345", "1234567", "abcdef", "12345a"} {
		if VerifyTOTP(c.Secret, bad, at) {
			t.Errorf("malformed code %q accepted", bad)
		}
	}
	if VerifyTOTP("", c.Code, at) {
		t.Error("empty secret should never verify")
	}
}
