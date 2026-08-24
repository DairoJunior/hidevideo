package authcrypto

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/binary"
	"errors"
	"time"
)

// Fernet decrypts (and encrypts) the TOTP secrets that
// backend/auth/postgres_user_repository.py stores in
// users.totp_secret_encrypted.
//
// Python uses cryptography.fernet.Fernet there. Fernet is a small, fully
// specified format — AES-128-CBC for confidentiality, HMAC-SHA256 for
// integrity — so reproducing it from the standard library is cheaper and
// easier to audit than taking a dependency, and it is the only way the Go
// server can log in a user who has 2FA enrolled without a data migration.
//
// Token layout (before base64url encoding):
//
//	0x80 | timestamp (8 bytes, big-endian) | IV (16) | ciphertext | HMAC (32)
//
// The HMAC covers every preceding byte. The key is 32 base64url-encoded bytes,
// split into a 16-byte signing key and a 16-byte encryption key.
type Fernet struct {
	signingKey    []byte
	encryptionKey []byte
}

// Errors are deliberately coarse. A caller must never branch on *why* a
// ciphertext failed to open — the only safe response is to refuse — so these
// exist to be logged, not to be handled differently from one another.
var (
	ErrFernetKey   = errors.New("authcrypto: TOTP_ENCRYPTION_KEY must be a 32-byte url-safe base64 key")
	ErrFernetToken = errors.New("authcrypto: stored TOTP secret could not be decrypted")
)

const (
	fernetVersion    = 0x80
	fernetHeaderSize = 1 + 8 + aes.BlockSize // version + timestamp + IV
	fernetHMACSize   = sha256.Size
)

// NewFernet parses the key. Mirrors Python's behaviour of rejecting a
// malformed key up front rather than failing later on the first secret.
func NewFernet(key string) (*Fernet, error) {
	// Python's Fernet accepts the padded url-safe alphabet; base64.b64decode
	// there is lenient about the standard alphabet too, but every key the
	// project generates comes from Fernet.generate_key(), which is url-safe.
	raw, err := base64.URLEncoding.DecodeString(key)
	if err != nil || len(raw) != 32 {
		return nil, ErrFernetKey
	}
	return &Fernet{signingKey: raw[:16], encryptionKey: raw[16:]}, nil
}

// Decrypt opens a stored token.
//
// No TTL check: Python calls Fernet.decrypt() without one, so a secret
// enrolled years ago must still open. Adding a TTL here would lock those users
// out of their own accounts.
func (f *Fernet) Decrypt(token []byte) ([]byte, error) {
	raw := make([]byte, base64.URLEncoding.DecodedLen(len(token)))
	n, err := base64.URLEncoding.Decode(raw, token)
	if err != nil {
		return nil, ErrFernetToken
	}
	raw = raw[:n]

	if len(raw) < fernetHeaderSize+fernetHMACSize {
		return nil, ErrFernetToken
	}
	body, mac := raw[:len(raw)-fernetHMACSize], raw[len(raw)-fernetHMACSize:]
	if body[0] != fernetVersion {
		return nil, ErrFernetToken
	}

	// Authenticate before decrypting: a CBC padding oracle is exactly what
	// this HMAC exists to prevent, so nothing below runs on unverified bytes.
	expected := hmac.New(sha256.New, f.signingKey)
	expected.Write(body)
	if subtle.ConstantTimeCompare(expected.Sum(nil), mac) != 1 {
		return nil, ErrFernetToken
	}

	iv := body[9:fernetHeaderSize]
	ciphertext := body[fernetHeaderSize:]
	if len(ciphertext) == 0 || len(ciphertext)%aes.BlockSize != 0 {
		return nil, ErrFernetToken
	}

	block, err := aes.NewCipher(f.encryptionKey)
	if err != nil {
		return nil, ErrFernetToken
	}
	plaintext := make([]byte, len(ciphertext))
	cipher.NewCBCDecrypter(block, iv).CryptBlocks(plaintext, ciphertext)
	return pkcs7Unpad(plaintext)
}

// Encrypt seals a secret in the same format, so a secret enrolled through the
// Go server is readable by the Python app that is still serving traffic beside
// it during the cutover.
func (f *Fernet) Encrypt(plaintext []byte, now time.Time) ([]byte, error) {
	iv := make([]byte, aes.BlockSize)
	if _, err := rand.Read(iv); err != nil {
		return nil, err
	}
	return f.seal(plaintext, now, iv)
}

// seal takes the IV so tests can pin a token byte-for-byte against Python's.
func (f *Fernet) seal(plaintext []byte, now time.Time, iv []byte) ([]byte, error) {
	block, err := aes.NewCipher(f.encryptionKey)
	if err != nil {
		return nil, err
	}
	padded := pkcs7Pad(plaintext, aes.BlockSize)
	ciphertext := make([]byte, len(padded))
	cipher.NewCBCEncrypter(block, iv).CryptBlocks(ciphertext, padded)

	body := make([]byte, 0, fernetHeaderSize+len(ciphertext)+fernetHMACSize)
	body = append(body, fernetVersion)
	body = binary.BigEndian.AppendUint64(body, uint64(now.Unix()))
	body = append(body, iv...)
	body = append(body, ciphertext...)

	mac := hmac.New(sha256.New, f.signingKey)
	mac.Write(body)
	body = mac.Sum(body)

	out := make([]byte, base64.URLEncoding.EncodedLen(len(body)))
	base64.URLEncoding.Encode(out, body)
	return out, nil
}

func pkcs7Pad(data []byte, blockSize int) []byte {
	// A full block of padding when the input is already aligned — dropping it
	// would make the padding ambiguous.
	n := blockSize - len(data)%blockSize
	out := make([]byte, len(data), len(data)+n)
	copy(out, data)
	for range n {
		out = append(out, byte(n))
	}
	return out
}

func pkcs7Unpad(data []byte) ([]byte, error) {
	if len(data) == 0 || len(data)%aes.BlockSize != 0 {
		return nil, ErrFernetToken
	}
	n := int(data[len(data)-1])
	if n == 0 || n > aes.BlockSize || n > len(data) {
		return nil, ErrFernetToken
	}
	// Constant-time over the padding bytes: the HMAC above already rules out
	// an oracle, but there is no reason to reintroduce one here.
	bad := 0
	for _, b := range data[len(data)-n:] {
		bad |= subtle.ConstantTimeByteEq(b, byte(n)) ^ 1
	}
	if bad != 0 {
		return nil, ErrFernetToken
	}
	return data[:len(data)-n], nil
}
