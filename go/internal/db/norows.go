package db

import (
	"errors"

	"github.com/jackc/pgx/v5"
)

// isNoRows distinguishes "the query ran but returned nothing" from "the query
// could not run". Split out so the readiness logic reads cleanly.
func isNoRows(err error) bool {
	return errors.Is(err, pgx.ErrNoRows)
}
