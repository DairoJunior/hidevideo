package authcrypto

import (
	"crypto/ed25519"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// The desktop pairing proofs are pinned against vectors emitted by the Python
// implementation, because that implementation is the one clients in the field
// were paired with. They hold Ed25519 keys and refresh tokens it minted and
// cannot be upgraded before the server is, so a byte that differs here logs
// every installed client out at once and there is no way back for them.
type desktopVectors struct {
	Secret string `json:"secret"`
	Hash   []struct {
		Input  string `json:"input"`
		SHA256 string `json:"sha256_hex"`
	} `json:"hash"`
	ExchangeMessages []struct {
		Code        string `json:"code"`
		Nonce       string `json:"nonce"`
		CallbackURI string `json:"callback_uri"`
		Message     string `json:"message_utf8"`
	} `json:"exchange_messages"`
	RefreshMessages []struct {
		RefreshToken string `json:"refresh_token"`
		SessionID    string `json:"session_id"`
		Message      string `json:"message_utf8"`
	} `json:"refresh_messages"`
	Nonces []struct {
		AuthorizationID string `json:"authorization_id"`
		CodeHash        string `json:"code_hash"`
		Nonce           string `json:"nonce"`
	} `json:"nonces"`
	PKCE []struct {
		Verifier  string `json:"verifier"`
		Challenge string `json:"challenge"`
	} `json:"pkce"`
	B64URLDecode []struct {
		Input          string `json:"input"`
		ExpectedLength int    `json:"expected_length"`
		OK             bool   `json:"ok"`
		Error          string `json:"error"`
		DecodedB64     string `json:"decoded_b64"`
	} `json:"b64url_decode"`
}

func loadDesktopVectors(t *testing.T) desktopVectors {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("testdata", "desktop_vectors.json"))
	if err != nil {
		t.Fatalf("read vectors: %v", err)
	}
	var vectors desktopVectors
	if err := json.Unmarshal(raw, &vectors); err != nil {
		t.Fatalf("parse vectors: %v", err)
	}
	return vectors
}

// Hash backs code_hash, state_hash and refresh_token_hash. The empty-string
// case is the one that matters: RevocationKey next door returns "" for "", and
// reusing it here would make a state_hash comparison disagree with Python.
func TestHashMatchesPython(t *testing.T) {
	for _, vector := range loadDesktopVectors(t).Hash {
		if got := Hash(vector.Input); got != vector.SHA256 {
			t.Errorf("Hash(%q) = %s, python = %s", vector.Input, got, vector.SHA256)
		}
	}
	if Hash("") == RevocationKey("") {
		t.Error("Hash and RevocationKey agree on the empty string; " +
			"RevocationKey's guard has leaked into the pairing hash")
	}
}

// The client signs these exact bytes. A separator, an ordering or a trailing
// newline that differs produces a signature the server cannot verify, and the
// failure looks like a bad key rather than a protocol mismatch.
func TestSignedMessagesMatchPython(t *testing.T) {
	vectors := loadDesktopVectors(t)

	for _, vector := range vectors.ExchangeMessages {
		got := string(ExchangeMessage(vector.Code, vector.Nonce, vector.CallbackURI))
		if got != vector.Message {
			t.Errorf("exchange message differs\n go     %q\n python %q", got, vector.Message)
		}
	}
	for _, vector := range vectors.RefreshMessages {
		got := string(RefreshMessage(vector.RefreshToken, vector.SessionID))
		if got != vector.Message {
			t.Errorf("refresh message differs\n go     %q\n python %q", got, vector.Message)
		}
	}
}

// The nonce is an HMAC over the authorization's id rendered as Python renders
// it — lowercase and hyphenated. Any other UUID rendering changes the nonce and
// therefore every signature taken over it.
func TestDesktopNonceMatchesPython(t *testing.T) {
	vectors := loadDesktopVectors(t)
	secret := []byte(vectors.Secret)

	for _, vector := range vectors.Nonces {
		got := DesktopNonce(secret, vector.AuthorizationID, vector.CodeHash)
		if got != vector.Nonce {
			t.Errorf("nonce for %s: go %s, python %s", vector.AuthorizationID, got, vector.Nonce)
		}
	}
}

// The challenge is sha256 of the verifier *string*, not of the 32 bytes it
// decodes to. Hashing the decoded bytes yields a plausible value that never
// matches, which is a hard failure to read from a 400.
func TestPKCEChallengeMatchesPython(t *testing.T) {
	for _, vector := range loadDesktopVectors(t).PKCE {
		got, err := PKCEChallenge(vector.Verifier)
		if err != nil {
			t.Errorf("PKCEChallenge(%q): %v", vector.Verifier, err)
			continue
		}
		if got != vector.Challenge {
			t.Errorf("PKCEChallenge(%q) = %s, python = %s", vector.Verifier, got, vector.Challenge)
		}
	}

	// Python's verifier.encode("ascii") raises, which reaches the client as the
	// same 400 as any other bad input rather than a 500.
	if _, err := PKCEChallenge("verificador-com-acentuação"); err != ErrNotASCII {
		t.Errorf("a non-ASCII verifier gave %v, want ErrNotASCII", err)
	}
}

// Strictness here is a security property, not tidiness: accepting a padded or
// standard-alphabet encoding would mean two spellings of the same key, and a
// comparison against a stored spelling could then be sidestepped.
func TestB64URLDecodeMatchesPython(t *testing.T) {
	for _, vector := range loadDesktopVectors(t).B64URLDecode {
		decoded, err := B64URLDecode(vector.Input, vector.ExpectedLength)
		if vector.OK {
			if err != nil {
				t.Errorf("B64URLDecode(%q) failed: %v, python accepted it", vector.Input, err)
				continue
			}
			if got := B64URLEncode(decoded); got != vector.DecodedB64 {
				t.Errorf("B64URLDecode(%q) = %s, python = %s", vector.Input, got, vector.DecodedB64)
			}
			continue
		}
		if err == nil {
			t.Errorf("B64URLDecode(%q) succeeded; python raised %s", vector.Input, vector.Error)
			continue
		}
		// The two error names are distinguishable in Python and are worth
		// keeping apart: one means the encoding is wrong, the other that the
		// key or signature is the wrong size.
		want := map[string]error{
			"invalid_base64url": ErrInvalidBase64URL,
			"invalid_length":    ErrInvalidLength,
		}[vector.Error]
		if want != nil && err != want {
			t.Errorf("B64URLDecode(%q) gave %v, python raised %s", vector.Input, err, vector.Error)
		}
	}
}

// The signature check itself, against a key pair generated here: the vectors
// pin the message bytes, and this pins that a signature over those bytes
// verifies and that tampering with any part of it does not.
func TestVerifyEd25519(t *testing.T) {
	public, private, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatalf("keygen: %v", err)
	}
	publicB64 := B64URLEncode(public)

	message := ExchangeMessage("a-code", "a-nonce", "http://127.0.0.1:1/callback")
	signature := B64URLEncode(ed25519.Sign(private, message))

	if err := VerifyEd25519(publicB64, signature, message); err != nil {
		t.Fatalf("a valid signature was refused: %v", err)
	}

	// Each of these is a way the proof could be wrong, and all of them have to
	// be one indistinguishable failure — telling a caller which half they got
	// wrong is telling an attacker the same thing.
	tampered := map[string]func(t *testing.T){
		"different message": func(t *testing.T) {
			if err := VerifyEd25519(publicB64, signature,
				ExchangeMessage("a-code", "a-nonce", "http://127.0.0.1:2/callback")); err != ErrInvalidProof {
				t.Errorf("a signature over a different callback verified: %v", err)
			}
		},
		"different key": func(t *testing.T) {
			other, _, _ := ed25519.GenerateKey(nil)
			if err := VerifyEd25519(B64URLEncode(other), signature, message); err != ErrInvalidProof {
				t.Errorf("a signature verified under the wrong key: %v", err)
			}
		},
		"padded signature": func(t *testing.T) {
			if err := VerifyEd25519(publicB64, signature+"=", message); err != ErrInvalidProof {
				t.Errorf("a padded signature was accepted: %v", err)
			}
		},
		"short key": func(t *testing.T) {
			if err := VerifyEd25519(B64URLEncode(public[:16]), signature, message); err != ErrInvalidProof {
				t.Errorf("a 16-byte key was accepted: %v", err)
			}
		},
	}
	for name, check := range tampered {
		t.Run(name, check)
	}
}

// The collapsed form is what gets stored and later echoed back, so it has to be
// computed before the length is bounded rather than after.
func TestCollapseWhitespace(t *testing.T) {
	cases := map[string]string{
		"  HideVideo   Desktop  ": "HideVideo Desktop",
		"a\t\nb":                  "a b",
		"":                        "",
		"   ":                     "",
		"single":                  "single",
	}
	for input, want := range cases {
		if got := CollapseWhitespace(input); got != want {
			t.Errorf("CollapseWhitespace(%q) = %q, want %q", input, got, want)
		}
	}
}

// 43 characters is what the desktop client's loopback listener requires (it
// refuses a code shorter than 40), so the length is contract rather than
// implementation detail.
func TestTokenURLSafe32IsFortyThreeCharacters(t *testing.T) {
	seen := map[string]bool{}
	for i := 0; i < 32; i++ {
		token, err := TokenURLSafe32()
		if err != nil {
			t.Fatalf("TokenURLSafe32: %v", err)
		}
		if len(token) != 43 {
			t.Fatalf("token is %d characters: %q", len(token), token)
		}
		if !b64urlStrict.MatchString(token) {
			t.Fatalf("token is not unpadded base64url: %q", token)
		}
		if seen[token] {
			t.Fatalf("TokenURLSafe32 repeated a value: %q", token)
		}
		seen[token] = true
	}
}
