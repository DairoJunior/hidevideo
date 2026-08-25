# Refute: [deploy/local-edge/README.md:174-196] The local-stack documentation ships a recipe that turns a forbidden local flag on by declaring the proce

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a63534477cf9d6acd`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 34
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a63534477cf9d6acd.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "real": true,
  "reasoning": "Verified end to end; could not refute.\n\nREADME text is verbatim as claimed. deploy/local-edge/README.md:157-162 warns that HIDEVIDEO_DIRECT_R2_UPLOAD must be 0 locally and that \"weakening the isolation guard to make a test easier would defeat the thing it exists for\". Lines 178-192 then give a docker run with -e HIDEVIDEO_ENVIRONMENT=development, -e HIDEVIDEO_DIRECT_R2_UPLOAD=1, --add-host \"db:<local-db IP>\", and the comment at 179-180: \"`db` rather than `local-db` because the TLS guard trusts that name in any environment; the isolation guard is skipped here.\"\n\nBoth guards are on the real startup path, called from Load in go/internal/config/config.go at line 339 (ValidateIsolation) and 359 (requireVerifiedTLS). Neither is test-only.\n\nThe isolation guard is gated on the exact string \"local\": engine/environment_policy.py:46-47 returns early unless HIDEVIDEO_ENVIRONMENT lowercases to \"local\", and the Go port carries the comment \"It is a no-op unless HIDEVIDEO_ENVIRONMENT is exactly \\\"local\\\"\" (config.go:582). HIDEVIDEO_DIRECT_R2_UPLOAD is in _DISABLED_LOCAL_FLAGS / disabledLocalFlags in both, so \"development\" is exactly what makes the forbidden =1 acceptable.\n\n`db` is trusted unconditionally while `local-db` is not. backend/persistence/settings.py:25-26: trusted_local_hosts = {\"\", \"localhost\", \"127.0.0.1\", \"::1\", \"db\"}; if host in trusted_local_hosts or (local_environment and host == \"local-db\"). Mirrored at config.go:653-654.\n\nThe trace, and why the recipe is self-defeating: the two guards are coupled through the same variable in opposite directions. (1) HIDEVIDEO_ENVIRONMENT=development disables ValidateIsolation, permitting DIRECT_R2_UPLOAD=1. (2) The same change revokes the local-db exemption in requireVerifiedTLS, since that exemption is conditioned on environment == \"local\". The compose DSN (compose.local.yml:62) points at local-db:5432 and there is no sslmode anywhere in the compose file, so the TLS check would now demand sslmode=verify-full plus PGSSLROOTCERT and refuse to start. (3) Renaming the host to `db` lands in the unconditional trusted set, so the check returns before ever inspecting sslmode. (4) --add-host db:<ip> exists solely to make that invented name resolve, as `db` is not a compose service. Environment has only three references in config.go (declaration, assignment, TLS call), confirming \"development\" is an arbitrary non-local token whose only effect is switching both guards off.\n\nThe README's stated rationale is factually correct, which distinguishes this from a mistake: the author understood the guard's shape and picked the hostname that evades it. Secrets detail confirmed at lines 188-190 (AUTH_SECRET_KEY, TOTP_ENCRYPTION_KEY, R2 credentials, HIDEVIDEO_INTERNAL_API_TOKEN copied by hand into a second container).\n\nMitigating, both already conceded by the claim: the database is the local compose Postgres so nothing production-facing is touched, and the workaround is disclosed rather than concealed. Severity is documentation/pattern, not a live vulnerability. Immaterial nits: settings.py:25 defines the set and :26 is the check (claim cites 26 for both); the recipe block is 178-192 within the cited 176-196."
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
Try to REFUTE this claim about /Users/user/hidevideo. Read the actual files before answering.
Say real=true only if you can trace the failure yourself.

Where: deploy/local-edge/README.md:174-196
Claim: The local-stack documentation ships a recipe that turns a forbidden local flag on by declaring the process non-local and then aliases the local Postgres to the hostname `db` specifically because _require_verified_tls trusts that name in every environment — routing around the TLS check rather than respecting it.
Claimed failure: Lines 157-162 correctly state that HIDEVIDEO_DIRECT_R2_UPLOAD must be 0 locally and that "weakening the isolation guard to make a test easier would defeat the thing it exists for". Lines 176-196 then give a `docker run` with `-e HIDEVIDEO_ENVIRONMENT=development -e HIDEVIDEO_DIRECT_R2_UPLOAD=1`, joined to the local compose network, plus `--add-host "db:<local-db IP>"` and the comment "`db` rather than `local-db` because the TLS guard trusts that name in any environment; the isolation guard is skipped here". backend/persistence/settings.py:26 and config.go:653 both put `db` in the unconditionally-trusted set, so a container that has declared itself `development` opens an unencrypted connection to Postgres and neither guard objects — the DSN's host was renamed until the check stopped applying. The database is local in this instance, so nothing production-facing is touched; what is shipped is the pattern, next to the paragraph warning against exactly it, and the R2 and internal-token secrets are copied by hand into a second container in the process.
````
