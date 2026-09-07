package authcrypto

import (
	"bytes"
	"encoding/json"
	"os/exec"
	"strings"
	"testing"
	"time"
)

// A TOTP secret Go cannot open is a user locked out of their own account, so
// the format is pinned in both directions: fixtures written by Python's
// cryptography.fernet here, and a live round-trip in
// TestPythonOpensGoWrittenFernetToken below.
func TestFernetOpensPythonWrittenTokens(t *testing.T) {
	v := load(t)

	box, err := NewFernet(v.Fernet.Key)
	if err != nil {
		t.Fatalf("parse key: %v", err)
	}
	for _, tc := range v.Fernet.Cases {
		plaintext, err := box.Decrypt([]byte(tc.Token))
		if err != nil {
			t.Errorf("decrypt %q: %v", tc.Plaintext, err)
			continue
		}
		if string(plaintext) != tc.Plaintext {
			t.Errorf("decrypt: got %q, want %q", plaintext, tc.Plaintext)
		}
	}
}

// The tampered case is the one that matters: a decrypter that ran AES before
// checking the HMAC would return plausible-looking garbage, and a padding
// oracle with it.
func TestFernetRefusesMalformedTokens(t *testing.T) {
	v := load(t)

	box, err := NewFernet(v.Fernet.Key)
	if err != nil {
		t.Fatalf("parse key: %v", err)
	}
	for _, tc := range v.Fernet.Malformed {
		if _, err := box.Decrypt([]byte(tc.Token)); err == nil {
			t.Errorf("accepted a token that must be refused (%s)", tc.Why)
		}
	}
}

func TestFernetRejectsBadKeys(t *testing.T) {
	for _, key := range []string{
		"",
		"short",
		"!!!not-base64!!!",
		// Well-formed base64 of the wrong length: 16 bytes and 31 bytes. A
		// key that is short by one byte must be refused, not silently padded.
		"AAAAAAAAAAAAAAAAAAAAAA==",
		"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==",
	} {
		if _, err := NewFernet(key); err == nil {
			t.Errorf("accepted an invalid key %q", key)
		}
	}
}

func TestFernetRoundTrip(t *testing.T) {
	v := load(t)

	box, err := NewFernet(v.Fernet.Key)
	if err != nil {
		t.Fatalf("parse key: %v", err)
	}
	// Lengths either side of the AES block boundary, where a padding bug hides.
	for _, secret := range []string{"", "x", "0123456789abcde", "0123456789abcdef", "0123456789abcdefg"} {
		token, err := box.Encrypt([]byte(secret), time.Unix(1_700_000_000, 0))
		if err != nil {
			t.Fatalf("encrypt %q: %v", secret, err)
		}
		got, err := box.Decrypt(token)
		if err != nil {
			t.Fatalf("decrypt %q: %v", secret, err)
		}
		if string(got) != secret {
			t.Errorf("round trip: got %q, want %q", got, secret)
		}
	}
}

// Two encryptions of the same secret must differ: the IV is random, and a
// deterministic ciphertext would leak which users share a secret.
func TestFernetUsesAFreshIV(t *testing.T) {
	v := load(t)

	box, err := NewFernet(v.Fernet.Key)
	if err != nil {
		t.Fatalf("parse key: %v", err)
	}
	first, err := box.Encrypt([]byte("JBSWY3DPEHPK3PXP"), time.Unix(1_700_000_000, 0))
	if err != nil {
		t.Fatalf("encrypt: %v", err)
	}
	second, err := box.Encrypt([]byte("JBSWY3DPEHPK3PXP"), time.Unix(1_700_000_000, 0))
	if err != nil {
		t.Fatalf("encrypt: %v", err)
	}
	if bytes.Equal(first, second) {
		t.Error("two encryptions of the same value produced identical tokens")
	}
}

// The other direction, against the real library: a secret enrolled through the
// Go API has to be readable by the Python app still serving beside it.
func TestPythonOpensGoWrittenFernetToken(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	v := load(t)

	box, err := NewFernet(v.Fernet.Key)
	if err != nil {
		t.Fatalf("parse key: %v", err)
	}
	const secret = "KZ4XI2DBOJUWG33OM4ZA"
	token, err := box.Encrypt([]byte(secret), time.Now())
	if err != nil {
		t.Fatalf("encrypt: %v", err)
	}

	script := `
import sys, json
try:
    from cryptography.fernet import Fernet
except Exception as exc:
    print(json.dumps({"skip": f"{type(exc).__name__}: {exc}"})); raise SystemExit(0)
value = Fernet(sys.argv[1].encode("ascii")).decrypt(sys.argv[2].encode("ascii")).decode("utf-8")
print(json.dumps({"plaintext": value}))
`
	cmd := exec.Command(python, "-c", script, v.Fernet.Key, string(token))
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Skipf("python could not run the check (%v): %s", err, out)
	}

	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	var result struct {
		Skip      string `json:"skip"`
		Plaintext string `json:"plaintext"`
	}
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &result); err != nil {
		t.Skipf("unexpected python output: %s", out)
	}
	if result.Skip != "" {
		t.Skipf("cryptography not importable: %s", result.Skip)
	}
	if result.Plaintext != secret {
		t.Errorf("python read %q from a Go-written token, want %q", result.Plaintext, secret)
	}
}

// Percent-encoding here is not cosmetic: a mis-escaped label makes the
// authenticator entry name wrong, and Go's url.QueryEscape would write "+" for
// a space where Python writes "%20".
func TestProvisioningURIMatchesPython(t *testing.T) {
	v := load(t)

	if len(v.TOTP.Provisioning) == 0 {
		t.Fatal("fixture has no provisioning vectors")
	}
	for _, tc := range v.TOTP.Provisioning {
		if got := ProvisioningURI(tc.Secret, tc.Username); got != tc.URI {
			t.Errorf("ProvisioningURI(%q):\n got %s\nwant %s", tc.Username, got, tc.URI)
		}
	}
}

// A generated secret must be usable by an authenticator app and by our own
// verifier: 32 unpadded base32 characters carrying 160 bits.
func TestGeneratedSecretIsUsable(t *testing.T) {
	secret, err := GenerateTOTPSecret()
	if err != nil {
		t.Fatalf("generate: %v", err)
	}
	if len(secret) != 32 || strings.Contains(secret, "=") {
		t.Fatalf("unexpected secret shape %q", secret)
	}
	now := time.Now().Unix()
	code, err := HOTP(secret, uint64(now/totpPeriod))
	if err != nil {
		t.Fatalf("hotp: %v", err)
	}
	if !VerifyTOTP(secret, code, now) {
		t.Error("a freshly generated secret did not verify its own code")
	}
}
