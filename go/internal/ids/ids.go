// Package ids mints and validates the UUIDs this service stores.
//
// Every primary key in the schema is a uuid written by the application (Python
// uses uuid.uuid4()), and several of them arrive from untrusted input — a token
// subject, a path parameter. Both concerns live here so the two packages that
// need them cannot drift apart, and so nothing has to reach for a dependency to
// format sixteen random bytes.
package ids

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"strings"
)

// New returns a random RFC 4122 version 4 identifier in the canonical
// lowercase form, matching what uuid.uuid4() writes.
func New() (string, error) {
	var raw [16]byte
	if _, err := rand.Read(raw[:]); err != nil {
		return "", err
	}
	raw[6] = (raw[6] & 0x0f) | 0x40 // version 4
	raw[8] = (raw[8] & 0x3f) | 0x80 // RFC 4122 variant
	return fmt.Sprintf("%x-%x-%x-%x-%x", raw[0:4], raw[4:6], raw[6:8], raw[8:10], raw[10:16]), nil
}

// IsUUID checks the canonical 8-4-4-4-12 hex form.
//
// Guarding before the query matters: pgx would reject a malformed value as a
// database error, which turns "no such user" into a 500 and hands a caller an
// error oracle for free.
func IsUUID(value string) bool {
	if len(value) != 36 {
		return false
	}
	for _, position := range [...]int{8, 13, 18, 23} {
		if value[position] != '-' {
			return false
		}
	}
	cleaned := strings.ReplaceAll(value, "-", "")
	if len(cleaned) != 32 {
		return false
	}
	_, err := hex.DecodeString(cleaned)
	return err == nil
}
