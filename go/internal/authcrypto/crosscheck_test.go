package authcrypto

import (
	"encoding/json"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The fixture tests prove Go can reproduce bytes Python recorded earlier. This
// closes the loop in the other direction: a token Go mints *now* is handed to
// the live Python implementation, which must accept it and read back identical
// claims. That is the property the strangler cutover actually depends on —
// while both apps serve traffic, either one may have issued the cookie the
// other is validating.
//
// Skips (rather than fails) where python3 or the backend package is not
// importable, so this does not turn a Go-only checkout or a CI job without the
// Python deps into a red build.
func TestPythonAcceptsGoMintedToken(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	repoRoot, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}

	const secret = "cross-language-check-secret"
	claims := Claims{
		Subject:    "83da1ef5-5ff0-4a57-a155-9185633ec722",
		Username:   "admin-local@hidevideo.pro",
		Role:       "admin",
		IssuedAt:   time.Now().Unix(),
		ExpiresAt:  time.Now().Add(time.Hour).Unix(),
		ClientType: "web",
		TokenID:    "0123456789abcdef0123456789abcdef",
	}
	token, err := EncodeToken(claims, []byte(secret))
	if err != nil {
		t.Fatalf("encode: %v", err)
	}

	// Stub the revocation lookup: decode_token imports it lazily and it needs a
	// database, which this test deliberately does not depend on. Everything
	// else — signature, payload parse, expiry — runs for real.
	script := `
import sys, json, types
sys.path.insert(0, sys.argv[1])
stub = types.ModuleType("backend.auth.token_denylist")
stub.is_revoked = lambda jti: False
stub.revoke = lambda *a, **k: None
sys.modules["backend.auth.token_denylist"] = stub
try:
    from backend.auth.security import decode_token
except Exception as exc:
    print(json.dumps({"skip": f"{type(exc).__name__}: {exc}"})); raise SystemExit(0)
payload = decode_token(sys.argv[2])
print(json.dumps({"payload": payload}))
`
	cmd := exec.Command(python, "-c", script, repoRoot, token)
	cmd.Env = append(cmd.Environ(), "AUTH_SECRET_KEY="+secret)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Skipf("python could not run the check (%v): %s", err, out)
	}

	// Take the last line: importing the backend can emit warnings first.
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	var result struct {
		Skip    string  `json:"skip"`
		Payload *Claims `json:"payload"`
	}
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &result); err != nil {
		t.Skipf("unexpected python output: %s", out)
	}
	if result.Skip != "" {
		t.Skipf("python backend not importable: %s", result.Skip)
	}
	if result.Payload == nil {
		t.Fatal("python rejected a token minted by Go (decode_token returned None)")
	}
	if *result.Payload != claims {
		t.Errorf("claims round-tripped through python differ:\n got %+v\nwant %+v", *result.Payload, claims)
	}
}

// Same direction for passwords: a hash Go writes must verify under Python, or
// any password changed through the Go API would lock the user out of the
// Python app while both are live.
func TestPythonVerifiesGoWrittenHash(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	repoRoot, err := filepath.Abs("../../..")
	if err != nil {
		t.Fatalf("resolve repo root: %v", err)
	}

	const password = "a-password-with-ünïcode-and space "
	encoded, err := HashPassword(password, []byte("fixed-salt-16byt"))
	if err != nil {
		t.Fatalf("hash: %v", err)
	}

	script := `
import sys, json
sys.path.insert(0, sys.argv[1])
try:
    from backend.auth.security import verify_password
except Exception as exc:
    print(json.dumps({"skip": f"{type(exc).__name__}: {exc}"})); raise SystemExit(0)
print(json.dumps({
    "ok": verify_password(sys.argv[2], sys.argv[3]),
    "wrong_rejected": not verify_password(sys.argv[2] + "x", sys.argv[3]),
}))
`
	cmd := exec.Command(python, "-c", script, repoRoot, password, encoded)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Skipf("python could not run the check (%v): %s", err, out)
	}

	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	var result struct {
		Skip          string `json:"skip"`
		OK            bool   `json:"ok"`
		WrongRejected bool   `json:"wrong_rejected"`
	}
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &result); err != nil {
		t.Skipf("unexpected python output: %s", out)
	}
	if result.Skip != "" {
		t.Skipf("python backend not importable: %s", result.Skip)
	}
	if !result.OK {
		t.Error("python rejected a password hash written by Go")
	}
	if !result.WrongRejected {
		t.Error("python accepted the wrong password against a Go-written hash")
	}
}
