package users

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

var (
	// ErrNotFound means no live account has that id or name. Soft-deleted rows
	// count as absent, exactly as the Python repository treats them.
	ErrNotFound = errors.New("users: account not found")
	// ErrUsernameTaken maps the unique-constraint violation to something the
	// handler can turn into a 409 instead of a 500.
	ErrUsernameTaken = errors.New("users: username already exists")
	// ErrTOTPKeyMissing is returned when a row carries an encrypted secret but
	// the process has no key to open it. Fails closed: a user with 2FA must not
	// be logged in without their second factor just because the key is absent.
	ErrTOTPKeyMissing = errors.New("users: TOTP_ENCRYPTION_KEY is required to read stored TOTP secrets")
)

// Store reads and writes accounts.
//
// cipher may be nil when TOTP_ENCRYPTION_KEY is unset. That is tolerable only
// as long as no account has a stored secret; the moment one does, every read
// touching it fails rather than silently dropping the second factor.
type Store struct {
	pool   *pgxpool.Pool
	cipher *authcrypto.Fernet
	now    func() time.Time
}

func NewStore(pool *pgxpool.Pool, cipher *authcrypto.Fernet) *Store {
	return &Store{pool: pool, cipher: cipher, now: func() time.Time { return time.Now().UTC() }}
}

// userColumns is shared by every read so the row scanner stays in one piece.
const userColumns = `id, username, password_hash, role, active,
                     totp_secret_encrypted, totp_enabled, created_at`

// GetByUsername resolves a login name. The lookup is on normalized_username,
// so "Admin" and " admin " reach the same account on both stacks.
func (s *Store) GetByUsername(ctx context.Context, username string) (*User, error) {
	row := s.pool.QueryRow(ctx, `
		select `+userColumns+`
		  from hidevideo.users
		 where normalized_username = $1 and deleted_at is null`,
		NormalizeUsername(username))
	return s.scanOne(ctx, row)
}

// GetByID resolves the subject of a session token.
func (s *Store) GetByID(ctx context.Context, id string) (*User, error) {
	if !ids.IsUUID(id) {
		// A token carrying a malformed subject is simply not a live account.
		// Python raises here and answers 500; a 401 is both more accurate and
		// harder to use as an error oracle.
		return nil, ErrNotFound
	}
	row := s.pool.QueryRow(ctx, `
		select `+userColumns+`
		  from hidevideo.users
		 where id = $1 and deleted_at is null`, id)
	return s.scanOne(ctx, row)
}

// List returns every live account, ordered by normalized_username as Python
// orders it, so the admin table does not reshuffle across the cutover.
func (s *Store) List(ctx context.Context) ([]User, error) {
	rows, err := s.pool.Query(ctx, `
		select `+userColumns+`
		  from hidevideo.users
		 where deleted_at is null
		 order by normalized_username`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []User
	ids := []string{}
	for rows.Next() {
		user, err := s.scanUser(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, user)
		ids = append(ids, user.ID)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	// One grouped query rather than the per-user lookup Python does: the admin
	// page reads every account at once and N+1 round trips to Supabase is a
	// cost with nothing to show for it.
	grants, err := s.modulesFor(ctx, s.pool, ids)
	if err != nil {
		return nil, err
	}
	for i := range out {
		out[i].AllowedModules = grants[out[i].ID]
	}
	return out, nil
}

// Create inserts a new account together with its module grants.
func (s *Store) Create(ctx context.Context, user User) error {
	createdAt := user.CreatedAt
	if createdAt.IsZero() {
		createdAt = s.now()
	}
	secret, err := s.encryptSecret(user.TOTPSecret)
	if err != nil {
		return err
	}

	return s.inTx(ctx, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `
			insert into hidevideo.users
				(id, username, normalized_username, password_hash, role, active,
				 totp_secret_encrypted, totp_enabled, created_at, updated_at)
			values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $9)`,
			user.ID, strings.TrimSpace(user.Username), NormalizeUsername(user.Username),
			user.PasswordHash, user.Role, user.Active, secret, user.TOTPEnabled, createdAt)
		if err != nil {
			return mapConstraint(err)
		}
		return replaceModules(ctx, tx, user)
	})
}

// Update writes the mutable fields back and replaces the grant set.
//
// Deliberately whole-row, like Python: the callers all read a user, change one
// thing and save. Keeping it that way means the two implementations cannot
// drift on which fields a save is allowed to touch.
func (s *Store) Update(ctx context.Context, user User) error {
	secret, err := s.encryptSecret(user.TOTPSecret)
	if err != nil {
		return err
	}
	if !ids.IsUUID(user.ID) {
		return ErrNotFound
	}

	return s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `
			update hidevideo.users
			   set username = $2, normalized_username = $3, password_hash = $4,
			       role = $5, active = $6, totp_secret_encrypted = $7,
			       totp_enabled = $8, updated_at = $9
			 where id = $1`,
			user.ID, strings.TrimSpace(user.Username), NormalizeUsername(user.Username),
			user.PasswordHash, user.Role, user.Active, secret, user.TOTPEnabled, s.now())
		if err != nil {
			return mapConstraint(err)
		}
		if tag.RowsAffected() != 1 {
			return ErrNotFound
		}
		if _, err := tx.Exec(ctx,
			`delete from hidevideo.user_module_permissions where user_id = $1`, user.ID); err != nil {
			return err
		}
		return replaceModules(ctx, tx, user)
	})
}

// SoftDelete deactivates an account, matching Python: the row stays for the
// foreign keys that jobs and uploads hold against it, and every read filters
// deleted_at. Reports whether a live row was actually affected.
func (s *Store) SoftDelete(ctx context.Context, id string) (bool, error) {
	if !ids.IsUUID(id) {
		return false, nil
	}
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.users
		   set active = false, deleted_at = $2, updated_at = $2
		 where id = $1 and deleted_at is null`, id, now)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// --- internals ------------------------------------------------------------

// rowScanner covers both pgx.Row and pgx.Rows so one scanner serves the single
// and multi-row reads.
type rowScanner interface {
	Scan(dest ...any) error
}

func (s *Store) scanOne(ctx context.Context, row pgx.Row) (*User, error) {
	user, err := s.scanUser(row)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	grants, err := s.modulesFor(ctx, s.pool, []string{user.ID})
	if err != nil {
		return nil, err
	}
	user.AllowedModules = grants[user.ID]
	return &user, nil
}

func (s *Store) scanUser(row rowScanner) (User, error) {
	var (
		user      User
		encrypted []byte
	)
	if err := row.Scan(&user.ID, &user.Username, &user.PasswordHash, &user.Role,
		&user.Active, &encrypted, &user.TOTPEnabled, &user.CreatedAt); err != nil {
		return User{}, err
	}
	secret, err := s.decryptSecret(encrypted)
	if err != nil {
		return User{}, err
	}
	user.TOTPSecret = secret
	return user, nil
}

// querier is the subset of the pool/tx surface the helpers need.
type querier interface {
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
}

func (s *Store) modulesFor(ctx context.Context, q querier, ids []string) (map[string][]string, error) {
	grants := make(map[string][]string, len(ids))
	if len(ids) == 0 {
		return grants, nil
	}
	rows, err := q.Query(ctx, `
		select user_id, module_id
		  from hidevideo.user_module_permissions
		 where user_id = any($1::uuid[])
		 order by module_id`, ids)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	for rows.Next() {
		var userID, moduleID string
		if err := rows.Scan(&userID, &moduleID); err != nil {
			return nil, err
		}
		grants[userID] = append(grants[userID], moduleID)
	}
	return grants, rows.Err()
}

// replaceModules writes the grant rows. Admins store none: they are granted
// everything at read time, so persisting a list for them would be a second
// source of truth that could disagree.
func replaceModules(ctx context.Context, tx pgx.Tx, user User) error {
	if user.IsAdmin() {
		return nil
	}
	modules := user.EffectiveModules()
	if len(modules) == 0 {
		return nil
	}
	batch := &pgx.Batch{}
	for _, module := range modules {
		batch.Queue(`insert into hidevideo.user_module_permissions (user_id, module_id)
		             values ($1, $2)`, user.ID, module)
	}
	return tx.SendBatch(ctx, batch).Close()
}

func (s *Store) decryptSecret(encrypted []byte) (string, error) {
	if len(encrypted) == 0 {
		return "", nil
	}
	if s.cipher == nil {
		return "", ErrTOTPKeyMissing
	}
	plaintext, err := s.cipher.Decrypt(encrypted)
	if err != nil {
		return "", err
	}
	return string(plaintext), nil
}

func (s *Store) encryptSecret(secret string) ([]byte, error) {
	if secret == "" {
		return nil, nil
	}
	if s.cipher == nil {
		return nil, ErrTOTPKeyMissing
	}
	return s.cipher.Encrypt([]byte(secret), s.now())
}

func (s *Store) inTx(ctx context.Context, fn func(pgx.Tx) error) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// mapConstraint turns the unique-username violation into a domain error.
// Anything else is a genuine failure and is passed through untouched.
func mapConstraint(err error) error {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" {
		return ErrUsernameTaken
	}
	return err
}
