# Local edge

A stand-in for the Cloudflare edge, for testing the strangler cutover locally.

In production Cloudflare routes by path: the surfaces the Go control plane has
taken over go to the Fly app, everything else still goes to the FastAPI
monolith. The local compose stack has no edge at all, so without this there is
no way to exercise the split from the real UI — only with `curl` against two
different ports.

Deliberately **not** part of `compose.local.yml`: that file's contract test
asserts the web container is the only published port
(`tests/test_local_compose_contract.py`), and this is a testing aid rather than
part of the isolated stack.

## Run it

Build the SPA first — the proxy mounts its output and the CSP include the build
generates, which carries that build's script hashes. `HIDEVIDEO_BUCKET_ORIGIN`
names the bucket in `connect-src`, `img-src` and `media-src`; without it the
strict policy blocks the result previews, which are fetched from the bucket
after a redirect:

```sh
(cd webapp && npm install && HIDEVIDEO_BUCKET_ORIGIN=http://127.0.0.1:9000 npm run build)
```

Then start the stack, and the control plane the edge proxies to. `nginx.conf`
names it rather than addressing it — `upstream go_control_plane { server
hv-go-api:8080; }` — so the container has to be called exactly `hv-go-api` and
sit on the compose network, and it has to be running before nginx starts: an
`upstream` name is resolved once, at startup, and nginx exits when it cannot be
resolved. The `resolver` line in the file is there for the one `proxy_pass`
that takes a variable, not for this.

Its environment is the one `compose.local.yml` gives `local-web`, because both
stacks read the same variables and have to address the same database and the
same bucket. `AUTH_SECRET_KEY` above all: sessions are signed with it, and
behind one edge a cookie minted by Go is presented to Python on the next
request. Take the values from `.env.local` rather than typing them in, and
export a `HIDEVIDEO_INTERNAL_API_TOKEN` first — it is not in that file, and any
string does:

```sh
docker build -t hidevideo-go-api go/

set -a; . ./.env.local; set +a
docker run -d --name hv-go-api --restart unless-stopped \
  --network hidevideo-local_default \
  -p 127.0.0.1:8090:8080 \
  -e HIDEVIDEO_ENVIRONMENT=local \
  -e DATABASE_URL="postgresql+psycopg://hidevideo_local:$POSTGRES_PASSWORD@local-db:5432/hidevideo_local" \
  -e AUTH_SECRET_KEY="$AUTH_SECRET_KEY" \
  -e AUTH_COOKIE_SECURE=0 \
  -e TOTP_ENCRYPTION_KEY="$TOTP_ENCRYPTION_KEY" \
  -e HIDEVIDEO_INTERNAL_API_TOKEN="$HIDEVIDEO_INTERNAL_API_TOKEN" \
  -e PUBLIC_BASE_URL=http://127.0.0.1:8081 \
  -e ADVERSARIAL_VIDEO_ALLOWED_ORIGINS=http://127.0.0.1:8081,http://127.0.0.1:8080 \
  -e ADVERSARIAL_VIDEO_ALLOWED_HOSTS=127.0.0.1,localhost \
  -e HIDEVIDEO_DISTRIBUTED_WORKERS=0 \
  -e HIDEVIDEO_DIRECT_R2_UPLOAD=0 \
  -e HIDEVIDEO_DESKTOP_PAIRING=0 \
  -e OBJECT_STORAGE_BACKEND=s3-local \
  -e R2_ENDPOINT_URL=http://local-object-store:9000 \
  -e R2_PUBLIC_ENDPOINT_URL=http://127.0.0.1:9000 \
  -e R2_BUCKET=hidevideo-local \
  -e R2_REGION=us-east-1 \
  -e R2_ACCESS_KEY_ID="$LOCAL_S3_ACCESS_KEY" \
  -e R2_SECRET_ACCESS_KEY="$LOCAL_S3_SECRET_KEY" \
  hidevideo-go-api
```

Most of that list exists to satisfy the isolation guard in
`go/internal/config/config.go`. With `HIDEVIDEO_ENVIRONMENT=local` it refuses to
start unless the database URL, the bucket endpoints and `PUBLIC_BASE_URL` all
name a local host, `R2_BUCKET` is exactly `hidevideo-local`,
`AUTH_COOKIE_SECURE` is `0`, and each of the three feature flags is present and
set to `0` — unset is a refusal, not a default. `TOTP_ENCRYPTION_KEY` is the one
that may legitimately be empty: without it an account that has enrolled 2FA
cannot sign in, and the server warns about that at boot. No Beam variables are
set, so nothing is dispatched and an admitted job stays `pending`. Nothing here
migrates anything either — Alembic is still Python's, and `/health/ready`
reports not-ready when the schema is not on the revision this build expects.

Then the edge itself:

```sh
docker run -d --name hv-edge --restart unless-stopped \
  --network hidevideo-local_default \
  -p 127.0.0.1:8080:8080 -p 127.0.0.1:8081:8081 \
  -v "$PWD/deploy/local-edge/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "$PWD/deploy/local-edge/proxy.inc:/etc/nginx/proxy.inc:ro" \
  -v "$PWD/deploy/local-edge/spa-headers.inc:/etc/nginx/spa-headers.inc:ro" \
  -v "$PWD/webapp:/srv/webapp:ro" \
  nginx:alpine
```

The object store also has to be reachable from the browser, or every download
and preview ends at a host only the API can resolve. `bucket.conf` publishes it
on loopback, passing the Host header through unchanged so the signature still
verifies, and the control plane needs
`R2_PUBLIC_ENDPOINT_URL=http://127.0.0.1:9000` so it signs against that address:

```sh
docker run -d --name hv-bucket --restart unless-stopped \
  --network hidevideo-local_default \
  -p 127.0.0.1:9000:9000 \
  -v "$PWD/deploy/local-edge/bucket.conf:/etc/nginx/nginx.conf:ro" \
  nginx:alpine
```

Two ports, on purpose:

- **<http://127.0.0.1:8081>** — the SPA at the root, with `/ws` and most of
  `/api` proxied to Go. Three prefixes stay on the Python monolith until those
  routes are cut over: `/api/uploads/`, `/api/upload` and `/api/compress/`. One origin, exactly the shape Cloudflare will serve: the
  export emits root-absolute asset paths, and the session cookie only travels
  because the two halves share an origin.
- **<http://127.0.0.1:8080>** — the old `frontend/`, against the same API, so
  the two can be used side by side while the rewrite proceeds.

The two upstreams stay reachable on their own ports for comparing the same
request against both: 8000 is published by `compose.local.yml`, and 8090 is the
host port the `hv-go-api` run above maps onto that container's 8080 — inside the
network the edge still reaches it as `hv-go-api:8080`.

`docker rm -f hv-edge hv-bucket` to stop them. Nothing else depends on either.

Rebuilding the SPA needs no restart, but a *changed policy* does:
`spa-headers.inc` is regenerated by every build and nginx reads it once, so
`docker exec hv-edge nginx -s reload` after `npm run build`. The mount is the
`webapp` directory rather than `webapp/out` on purpose — `next build` deletes
and recreates `out`, and a bind mount of it would keep pointing at the
directory that was deleted.

One route is split by query string rather than by path, and only on 8080:
`nginx.conf` maps `$arg_resolution` to an upstream, sending an empty value or
`original` to Go and everything else to Python. That is the `?resolution=WxH`
carve-out — the sizes `_VALID_RESOLUTIONS` in `backend/api/routes_export.py`
accepts, `1080x1920` among them — and it is still Python's because the rescale
is an inline ffmpeg re-encode (`_rescale_video`) that cannot finish inside the
plain navigation the download button performs. Go's `/api/export/{job_id}`
answers 501 and logs a warning if one reaches it anyway, so an edge that has
drifted from the build shows up as a failed download rather than as a file at
the wrong size. Port 8081 has no such map, because the SPA never sends
`resolution` — only `frontend/js/app.js` does — so every export from the SPA
origin goes to Go.

Expect that route to differ in shape between the two stacks even without the
parameter: Go answers 302 to a signed bucket URL and never reads the media,
while Python answers with the bytes, fetching the object to local disk first if
the result is not already there. `curl -i` against `:8090` and `:8000` shows one
of each.

## Exercising the direct upload path

The local stack cannot do it. `HIDEVIDEO_DIRECT_R2_UPLOAD` must be `0` in a
local environment — `engine/environment_policy.py` and its Go port both refuse
to start otherwise — so `/health/ready` reports `direct_r2_upload: false` and
the SPA correctly chooses the chunked transport. That is the right behaviour to
leave in place; weakening the isolation guard to make a test easier would
defeat the thing it exists for.

To exercise the direct path anyway, run a *second*, non-local control plane
against the same database and bucket. Two things make it work:

- **A browser-reachable bucket.** MinIO is deliberately unpublished, so nothing
  outside the compose network can resolve `local-object-store:9000` — including
  the browser that has to PUT to it. An nginx forwarder publishes it on
  loopback, passing the Host header through unchanged, because SigV4 signs the
  host and the bucket recomputes the signature over the one it receives.
- **`R2_PUBLIC_ENDPOINT_URL`.** The API still reaches the bucket internally;
  only the presigned URLs it hands out are built with the public address.
  Unset in production, where R2 has one address for everyone.

`hv-bucket` above already covers the first point. Then:

```sh
# A non-local control plane. `db` rather than `local-db` because the TLS guard
# trusts that name in any environment; the isolation guard is skipped here.
docker run -d --name hv-go-direct --network hidevideo-local_default \
  --add-host "db:$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' hidevideo-local-local-db-1)" \
  -p 127.0.0.1:8091:8080 \
  -e HIDEVIDEO_ENVIRONMENT=development \
  -e HIDEVIDEO_DIRECT_R2_UPLOAD=1 \
  -e R2_ENDPOINT_URL=http://local-object-store:9000 \
  -e R2_PUBLIC_ENDPOINT_URL=http://127.0.0.1:9000 \
  # ...plus DATABASE_URL (host `db`), AUTH_SECRET_KEY, TOTP_ENCRYPTION_KEY,
  # R2_BUCKET, R2_REGION, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY,
  # OBJECT_STORAGE_BACKEND and HIDEVIDEO_INTERNAL_API_TOKEN from hv-go-api.
  hidevideo-go-api
```

No worker platform is configured locally, so nothing opens the object and the
upload stays `uploaded_unverified` — the client waits, correctly, until it
times out. Post the verdict a worker would post to see the wait end:

```sh
curl -X POST http://127.0.0.1:8091/internal/uploads/$UPLOAD_ID/validated \
  -H "Authorization: Bearer $HIDEVIDEO_INTERNAL_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"worker_id":"manual","byte_size":123,"checksum":"'$(printf '0%.0s' {1..64})'","media_facts":{"width":640,"height":480}}'
```

`.../rejected` with `{"worker_id":"manual","reason":"..."}` exercises the other
outcome. `docker rm -f hv-go-direct` when finished.

The same shape drives a job to completion, which is how the progress and
comparison screens are exercised without a worker: post
`/internal/jobs/{id}/progress` a few times, then `/internal/jobs/{id}/complete`
with an `object_key`. Note these go to the API directly (`:8090`), never through
the SPA origin — `/internal/` is deliberately not routed there, and in
production Beam reaches the Fly app rather than passing through Cloudflare.

## Keeping it honest

The `location` list in `nginx.conf` must track the routes registered in
`go/internal/httpapi/server.go`. A path that Go serves but the edge does not
list will silently keep being answered by Python, which looks like the cutover
working when it is not.
