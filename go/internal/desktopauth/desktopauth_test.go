package desktopauth

import (
	"context"
	"crypto/ed25519"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// --- a repository that records what reached it ----------------------------

type fakeRepo struct {
	authorizations map[string]*Authorization // by code hash
	sessions       map[string]*Session       // by id
	byRefresh      map[string]*Session       // by current or historical hash

	pendingFull bool
	activeFull  bool

	consumed        []string
	revokedFamilies []string
}

func newFakeRepo() *fakeRepo {
	return &fakeRepo{
		authorizations: map[string]*Authorization{},
		sessions:       map[string]*Session{},
		byRefresh:      map[string]*Session{},
	}
}

func (f *fakeRepo) CreateAuthorization(_ context.Context, row Authorization, _ int) (*Authorization, error) {
	if f.pendingFull {
		return nil, nil
	}
	stored := row
	f.authorizations[row.CodeHash] = &stored
	return &stored, nil
}

func (f *fakeRepo) GetAuthorization(_ context.Context, codeHash string, now time.Time) (*Authorization, error) {
	row, ok := f.authorizations[codeHash]
	if !ok || row.State != "pending" || !row.ExpiresAt.After(now) {
		return nil, nil
	}
	return row, nil
}

func (f *fakeRepo) ConsumeAuthorization(_ context.Context, codeHash string, now time.Time) (*Authorization, error) {
	row, ok := f.authorizations[codeHash]
	if !ok || row.State != "pending" || !row.ExpiresAt.After(now) {
		return nil, nil
	}
	row.State = "consumed"
	f.consumed = append(f.consumed, codeHash)
	return row, nil
}

func (f *fakeRepo) CreateSession(_ context.Context, row Session, _ int) (*Session, error) {
	if f.activeFull {
		return nil, nil
	}
	stored := row
	f.sessions[row.ID] = &stored
	f.byRefresh[row.RefreshTokenHash] = &stored
	return &stored, nil
}

func (f *fakeRepo) FindRefresh(_ context.Context, tokenHash string) (*Session, error) {
	return f.byRefresh[tokenHash], nil
}

func (f *fakeRepo) RotateRefresh(_ context.Context, sessionID, currentHash, replacementHash string, expiresAt, _ time.Time) (*Session, error) {
	row, ok := f.sessions[sessionID]
	if !ok || row.RefreshTokenHash != currentHash {
		return nil, nil
	}
	row.RefreshTokenHash = replacementHash
	row.RefreshCount++
	row.ExpiresAt = expiresAt
	// The old hash stays resolvable, which is what makes reuse detectable.
	f.byRefresh[replacementHash] = row
	return row, nil
}

func (f *fakeRepo) RevokeRefreshFamily(_ context.Context, familyID, why string, now time.Time) error {
	f.revokedFamilies = append(f.revokedFamilies, familyID+":"+why)
	for _, row := range f.sessions {
		if row.FamilyID == familyID {
			stamp := now
			row.RevokedAt = &stamp
			row.RevokedReason = why
			row.State = "revoked"
		}
	}
	return nil
}

func (f *fakeRepo) RevokeSession(_ context.Context, sessionID, userID, why string, now time.Time) (*Session, error) {
	row, ok := f.sessions[sessionID]
	if !ok || row.UserID != userID || row.RevokedAt != nil {
		return nil, nil
	}
	stamp := now
	row.RevokedAt = &stamp
	row.RevokedReason = why
	row.State = "revoked"
	return row, nil
}

func (f *fakeRepo) ListUserSessions(_ context.Context, userID string, _ time.Time) ([]Session, error) {
	var out []Session
	for _, row := range f.sessions {
		if row.UserID == userID {
			out = append(out, *row)
		}
	}
	return out, nil
}

// --- harness --------------------------------------------------------------

const testUserID = "83da1ef5-5ff0-4a57-a155-9185633ec722"

type harness struct {
	service *Service
	repo    *fakeRepo
	user    users.User
	private ed25519.PrivateKey
	public  string
	minted  []string
	ids     int
}

func newHarness(t *testing.T) *harness {
	t.Helper()
	public, private, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatalf("keygen: %v", err)
	}

	h := &harness{
		repo:    newFakeRepo(),
		user:    users.User{ID: testUserID, Username: "operator", Role: users.RoleUser, Active: true},
		private: private,
		public:  authcrypto.B64URLEncode(public),
	}
	h.service = New(h.repo,
		func(context.Context, string) (*users.User, error) { return &h.user, nil },
		func(_ users.User, sessionID string, _ time.Duration) (string, error) {
			h.minted = append(h.minted, sessionID)
			return "access-token-for-" + sessionID, nil
		},
		[]byte("test-secret"))

	// Deterministic ids so an assertion can name one.
	h.service.newID = func() (string, error) {
		h.ids++
		return [...]string{
			"11111111-1111-4111-8111-111111111111",
			"22222222-2222-4222-8222-222222222222",
			"33333333-3333-4333-8333-333333333333",
			"44444444-4444-4444-8444-444444444444",
		}[(h.ids-1)%4], nil
	}
	return h
}

// validInput is a request that passes every check, so a test can break exactly
// one thing and know that is what failed.
func (h *harness) validInput() AuthorizeInput {
	return AuthorizeInput{
		PKCEChallenge: mustChallenge("7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4"),
		PublicKey:     h.public,
		StateHash:     authcrypto.Hash("some-state-secret"),
		CallbackURI:   "http://127.0.0.1:53117/callback",
		ClientName:    "  HideVideo   Desktop  ",
	}
}

func mustChallenge(verifier string) string {
	challenge, err := authcrypto.PKCEChallenge(verifier)
	if err != nil {
		panic(err)
	}
	return challenge
}

// pair runs the whole flow and returns the credentials.
func (h *harness) pair(t *testing.T) (*Credentials, string) {
	t.Helper()
	ctx := context.Background()
	verifier := "7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4"
	state := "some-state-secret"

	code, err := h.service.Authorize(ctx, h.user, h.validInput())
	if err != nil {
		t.Fatalf("Authorize: %v", err)
	}
	nonce, err := h.service.Challenge(ctx, code)
	if err != nil {
		t.Fatalf("Challenge: %v", err)
	}
	callback := "http://127.0.0.1:53117/callback"
	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.ExchangeMessage(code, nonce, callback)))

	credentials, err := h.service.Exchange(ctx, ExchangeInput{
		Code: code, Verifier: verifier, State: state,
		CallbackURI: callback, Signature: signature,
	})
	if err != nil {
		t.Fatalf("Exchange: %v", err)
	}
	return credentials, code
}

// --- the open-redirect guard ----------------------------------------------

// The authorization code travels in this URL's query string, so anything that
// widens the guard hands the code to whoever owns the wider target.
func TestOnlyExactLoopbackCallbacksAreAccepted(t *testing.T) {
	accepted := []string{
		"http://127.0.0.1:53117/callback",
		"http://127.0.0.1:1/callback",
		"http://127.0.0.1:65535/callback",
		"http://[::1]:9/callback",
	}
	for _, uri := range accepted {
		if !IsExactLoopbackCallback(uri) {
			t.Errorf("rejected a valid callback: %s", uri)
		}
	}

	refused := map[string]string{
		"https://127.0.0.1:1/callback":             "wrong scheme",
		"http://localhost:1/callback":              "a name can be made to resolve elsewhere",
		"http://127.0.0.1/callback":                "no port",
		"http://127.0.0.1:0/callback":              "port zero",
		"http://127.0.0.1:70000/callback":          "port out of range",
		"http://127.0.0.1:1/callback/":             "trailing slash is a different path",
		"http://127.0.0.1:1/cb":                    "wrong path",
		"http://127.0.0.1:1/callback?x=1":          "a query would carry alongside the code",
		"http://127.0.0.1:1/callback#f":            "fragment",
		"http://user@127.0.0.1:1/callback":         "userinfo",
		"http://user:pw@127.0.0.1:1/callback":      "userinfo with a password",
		"http://127.0.0.1:1@evil.example/callback": "userinfo that looks like the host",
		"http://evil.example/callback":             "not loopback at all",
		"http://[::2]:1/callback":                  "a different v6 address",
		"":                                         "empty",
		"not a url":                                "unparseable",
	}
	for uri, why := range refused {
		if IsExactLoopbackCallback(uri) {
			t.Errorf("accepted %q — %s", uri, why)
		}
	}
}

// --- authorize ------------------------------------------------------------

// The order is observable: a request failing two checks fails on the first, and
// a client that has learned to expect one reason would otherwise see another.
func TestAuthorizeValidationOrderMatchesPython(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()

	cases := []struct {
		name   string
		mutate func(*AuthorizeInput)
		want   string
	}{
		{"bad callback beats everything", func(in *AuthorizeInput) {
			in.CallbackURI = "http://evil.example/callback"
			in.PKCEChallenge = "short"
			in.StateHash = "nonsense"
			in.ClientName = ""
		}, "loopback_callback_required"},
		{"challenge length beats its encoding", func(in *AuthorizeInput) {
			in.PKCEChallenge = "!!!"
		}, "pkce_s256_required"},
		{"challenge encoding", func(in *AuthorizeInput) {
			in.PKCEChallenge = "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		}, "invalid_base64url"},
		{"public key encoding", func(in *AuthorizeInput) {
			in.PublicKey = "not+base64url/at-all"
		}, "invalid_base64url"},
		{"public key length", func(in *AuthorizeInput) {
			in.PublicKey = authcrypto.B64URLEncode([]byte("sixteen bytes!!!"))
		}, "invalid_length"},
		{"state hash must be lowercase hex", func(in *AuthorizeInput) {
			in.StateHash = "ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789"
		}, "invalid_state_hash"},
		{"client name after collapsing", func(in *AuthorizeInput) {
			in.ClientName = "   \t\n  "
		}, "invalid_client_name"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			in := h.validInput()
			tc.mutate(&in)
			_, err := h.service.Authorize(ctx, h.user, in)
			if got := ReasonOf(err); got != tc.want {
				t.Errorf("reason %q, want %q (err %v)", got, tc.want, err)
			}
		})
	}
}

// The collapsed name is what gets stored, because it is what a person later
// sees in the list of connected clients.
func TestAuthorizeStoresTheCollapsedClientName(t *testing.T) {
	h := newHarness(t)
	code, err := h.service.Authorize(context.Background(), h.user, h.validInput())
	if err != nil {
		t.Fatalf("Authorize: %v", err)
	}
	row := h.repo.authorizations[authcrypto.Hash(code)]
	if row.ClientName != "HideVideo Desktop" {
		t.Errorf("stored client name %q", row.ClientName)
	}
	if row.State != "pending" {
		t.Errorf("stored state %q", row.State)
	}
}

// Hitting the cap is a refusal, not a failure: Python raises ValueError, so it
// is a 400 and the client knows to stop rather than to retry.
func TestPendingAuthorizationCapIsARefusal(t *testing.T) {
	h := newHarness(t)
	h.repo.pendingFull = true

	_, err := h.service.Authorize(context.Background(), h.user, h.validInput())
	if got := ReasonOf(err); got != "too_many_pending_authorizations" {
		t.Errorf("reason %q (err %v)", got, err)
	}
}

// --- challenge ------------------------------------------------------------

// Idempotent and non-consuming, so a client that lost the response can ask
// again rather than being locked out of its own pairing.
func TestChallengeIsRepeatableAndConsumesNothing(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()

	code, err := h.service.Authorize(ctx, h.user, h.validInput())
	if err != nil {
		t.Fatalf("Authorize: %v", err)
	}
	first, err := h.service.Challenge(ctx, code)
	if err != nil {
		t.Fatalf("Challenge: %v", err)
	}
	second, err := h.service.Challenge(ctx, code)
	if err != nil {
		t.Fatalf("Challenge again: %v", err)
	}
	if first != second {
		t.Errorf("the nonce changed between calls: %s then %s", first, second)
	}
	if len(h.repo.consumed) != 0 {
		t.Error("challenge consumed the authorization")
	}
}

func TestChallengeRejectsAShortCodeWithoutTouchingTheDatabase(t *testing.T) {
	h := newHarness(t)
	if _, err := h.service.Challenge(context.Background(), "too-short"); ReasonOf(err) != "invalid_or_expired_code" {
		t.Errorf("err %v", err)
	}
}

// --- exchange -------------------------------------------------------------

func TestExchangePairsTheClient(t *testing.T) {
	h := newHarness(t)
	credentials, code := h.pair(t)

	if credentials.AccessToken == "" || credentials.RefreshToken == "" {
		t.Fatal("credentials are incomplete")
	}
	if credentials.ExpiresIn != 900 {
		t.Errorf("expires_in %d, want 900", credentials.ExpiresIn)
	}
	if len(credentials.RefreshToken) != 43 {
		t.Errorf("refresh token is %d characters", len(credentials.RefreshToken))
	}
	if len(h.repo.consumed) != 1 || h.repo.consumed[0] != authcrypto.Hash(code) {
		t.Errorf("consumed %v", h.repo.consumed)
	}
	// The session carries the key it was paired with, which is what a later
	// refresh signature is verified against.
	row := h.repo.sessions[credentials.SessionID]
	if row.PublicKey != h.public || row.ClientName != "HideVideo Desktop" {
		t.Errorf("session did not inherit the authorization: %+v", row)
	}
}

// The code is single-use, and that is enforced by consuming the row rather than
// by anything the client does.
func TestExchangeIsSingleUse(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	credentials, code := h.pair(t)
	_ = credentials

	nonce := authcrypto.DesktopNonce([]byte("test-secret"),
		"11111111-1111-4111-8111-111111111111", authcrypto.Hash(code))
	callback := "http://127.0.0.1:53117/callback"
	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.ExchangeMessage(code, nonce, callback)))

	_, err := h.service.Exchange(ctx, ExchangeInput{
		Code: code, Verifier: "7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4",
		State: "some-state-secret", CallbackURI: callback, Signature: signature,
	})
	if ReasonOf(err) != "invalid_or_expired_code" {
		t.Errorf("a second exchange gave %v", err)
	}
}

// Each of the three proofs has to fail on its own, and none of them may consume
// the code — a client that mistypes one can correct it inside the minute.
func TestExchangeRequiresAllThreeProofsAndConsumesNothingOnFailure(t *testing.T) {
	verifier := "7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4"
	callback := "http://127.0.0.1:53117/callback"

	cases := []struct {
		name   string
		mutate func(*ExchangeInput)
		want   string
	}{
		{"a different callback", func(in *ExchangeInput) {
			in.CallbackURI = "http://127.0.0.1:9999/callback"
		}, "callback_mismatch"},
		{"the wrong state secret", func(in *ExchangeInput) {
			in.State = "not-the-state"
		}, "state_mismatch"},
		{"the wrong PKCE verifier", func(in *ExchangeInput) {
			in.Verifier = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
		}, "pkce_verification_failed"},
		{"a non-ASCII verifier", func(in *ExchangeInput) {
			in.Verifier = "verificador-com-acentuação"
		}, "pkce_verification_failed"},
		{"a signature from another key", func(in *ExchangeInput) {
			_, other, _ := ed25519.GenerateKey(nil)
			in.Signature = authcrypto.B64URLEncode(ed25519.Sign(other,
				authcrypto.ExchangeMessage(in.Code, "whatever", callback)))
		}, "invalid_proof"},
		{"no signature at all", func(in *ExchangeInput) {
			in.Signature = ""
		}, "invalid_proof"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			h := newHarness(t)
			ctx := context.Background()
			code, err := h.service.Authorize(ctx, h.user, h.validInput())
			if err != nil {
				t.Fatalf("Authorize: %v", err)
			}
			nonce, err := h.service.Challenge(ctx, code)
			if err != nil {
				t.Fatalf("Challenge: %v", err)
			}
			in := ExchangeInput{
				Code: code, Verifier: verifier, State: "some-state-secret",
				CallbackURI: callback,
				Signature: authcrypto.B64URLEncode(ed25519.Sign(h.private,
					authcrypto.ExchangeMessage(code, nonce, callback))),
			}
			tc.mutate(&in)

			_, err = h.service.Exchange(ctx, in)
			if got := ReasonOf(err); got != tc.want {
				t.Errorf("reason %q, want %q (err %v)", got, tc.want, err)
			}
			if len(h.repo.consumed) != 0 {
				t.Error("a failed exchange consumed the code")
			}
		})
	}
}

// The browser half of the flow was authorised when it ran; the account can have
// been deactivated between then and the exchange.
func TestExchangeRefusesADeactivatedAccount(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()

	code, _ := h.service.Authorize(ctx, h.user, h.validInput())
	nonce, _ := h.service.Challenge(ctx, code)
	callback := "http://127.0.0.1:53117/callback"
	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.ExchangeMessage(code, nonce, callback)))

	h.user.Active = false

	_, err := h.service.Exchange(ctx, ExchangeInput{
		Code: code, Verifier: "7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4",
		State: "some-state-secret", CallbackURI: callback, Signature: signature,
	})
	if ReasonOf(err) != "inactive_user" {
		t.Errorf("err %v", err)
	}
}

// --- refresh --------------------------------------------------------------

func TestRefreshRotatesTheToken(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	credentials, _ := h.pair(t)

	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.RefreshMessage(credentials.RefreshToken, credentials.SessionID)))

	next, err := h.service.Refresh(ctx, credentials.RefreshToken, credentials.SessionID, signature)
	if err != nil {
		t.Fatalf("Refresh: %v", err)
	}
	if next.RefreshToken == credentials.RefreshToken {
		t.Error("the refresh token was not rotated")
	}
	if next.SessionID != credentials.SessionID {
		t.Error("refreshing changed the session id")
	}
}

// Presenting a spent token means two parties hold the chain. That cannot be
// told apart from the real client having been cloned, so the whole family goes
// — the honest client is logged out too, which is the right trade.
func TestReplayingASpentRefreshTokenRevokesTheFamily(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	credentials, _ := h.pair(t)

	sign := func(token, session string) string {
		return authcrypto.B64URLEncode(ed25519.Sign(h.private,
			authcrypto.RefreshMessage(token, session)))
	}

	if _, err := h.service.Refresh(ctx, credentials.RefreshToken, credentials.SessionID,
		sign(credentials.RefreshToken, credentials.SessionID)); err != nil {
		t.Fatalf("first refresh: %v", err)
	}

	// The original token again.
	_, err := h.service.Refresh(ctx, credentials.RefreshToken, credentials.SessionID,
		sign(credentials.RefreshToken, credentials.SessionID))
	if ReasonOf(err) != "refresh_reuse" {
		t.Fatalf("replay gave %v, want refresh_reuse", err)
	}
	if len(h.repo.revokedFamilies) != 1 {
		t.Fatalf("families revoked: %v", h.repo.revokedFamilies)
	}
	if row := h.repo.sessions[credentials.SessionID]; row.RevokedReason != "refresh_reuse" {
		t.Errorf("session not revoked: %+v", row)
	}
}

// A leaked refresh token alone is not enough: the caller has to still hold the
// private key the session was paired with.
func TestRefreshRequiresTheSessionsKey(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	credentials, _ := h.pair(t)

	_, other, _ := ed25519.GenerateKey(nil)
	signature := authcrypto.B64URLEncode(ed25519.Sign(other,
		authcrypto.RefreshMessage(credentials.RefreshToken, credentials.SessionID)))

	_, err := h.service.Refresh(ctx, credentials.RefreshToken, credentials.SessionID, signature)
	if ReasonOf(err) != "invalid_proof" {
		t.Errorf("err %v", err)
	}
}

// A refresh token is bound to its session; presenting it under another id is
// not a valid refresh even though the token itself is current.
func TestRefreshIsBoundToItsSession(t *testing.T) {
	h := newHarness(t)
	credentials, _ := h.pair(t)

	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.RefreshMessage(credentials.RefreshToken, credentials.SessionID)))

	_, err := h.service.Refresh(context.Background(), credentials.RefreshToken,
		"99999999-9999-4999-8999-999999999999", signature)
	if ReasonOf(err) != "invalid_refresh" {
		t.Errorf("err %v", err)
	}
}

func TestRefreshGenerationLimitRevokesTheFamily(t *testing.T) {
	h := newHarness(t)
	credentials, _ := h.pair(t)
	h.repo.sessions[credentials.SessionID].RefreshCount = MaxRefreshGenerations

	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.RefreshMessage(credentials.RefreshToken, credentials.SessionID)))

	_, err := h.service.Refresh(context.Background(), credentials.RefreshToken,
		credentials.SessionID, signature)
	if ReasonOf(err) != "refresh_limit" {
		t.Errorf("err %v", err)
	}
	if len(h.repo.revokedFamilies) != 1 {
		t.Errorf("families revoked: %v", h.repo.revokedFamilies)
	}
}

// --- revoke and list ------------------------------------------------------

// Scoped to the owner, so one account cannot end another's session.
func TestRevokeIsScopedToTheOwner(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	credentials, _ := h.pair(t)

	err := h.service.Revoke(ctx, credentials.SessionID, "00000000-0000-0000-0000-000000000000", "manual")
	if ReasonOf(err) != "session_not_found" {
		t.Fatalf("another user's revoke gave %v", err)
	}
	if h.repo.sessions[credentials.SessionID].RevokedAt != nil {
		t.Error("the session was revoked by the wrong user")
	}

	if err := h.service.Revoke(ctx, credentials.SessionID, testUserID, "manual"); err != nil {
		t.Fatalf("the owner's revoke failed: %v", err)
	}
	// Idempotence: a client retrying a logout must not see an error it will
	// treat as a failure to log out.
	if err := h.service.Revoke(ctx, credentials.SessionID, testUserID, "manual"); ReasonOf(err) != "session_not_found" {
		t.Errorf("a repeated revoke gave %v", err)
	}
}

func TestActiveSessionCapIsARefusal(t *testing.T) {
	h := newHarness(t)
	h.repo.activeFull = true
	ctx := context.Background()

	code, _ := h.service.Authorize(ctx, h.user, h.validInput())
	nonce, _ := h.service.Challenge(ctx, code)
	callback := "http://127.0.0.1:53117/callback"
	signature := authcrypto.B64URLEncode(ed25519.Sign(h.private,
		authcrypto.ExchangeMessage(code, nonce, callback)))

	_, err := h.service.Exchange(ctx, ExchangeInput{
		Code: code, Verifier: "7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4",
		State: "some-state-secret", CallbackURI: callback, Signature: signature,
	})
	if ReasonOf(err) != "too_many_active_desktop_sessions" {
		t.Errorf("err %v", err)
	}
}
