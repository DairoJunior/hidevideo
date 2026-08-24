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
generates, which carries that build's script hashes:

```sh
(cd webapp && npm install && npm run build)
```

Then start the stack and the control plane, and:

```sh
docker run -d --name hv-edge --restart unless-stopped \
  --network hidevideo-local_default \
  -p 127.0.0.1:8080:8080 -p 127.0.0.1:8081:8081 \
  -v "$PWD/deploy/local-edge/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "$PWD/deploy/local-edge/proxy.inc:/etc/nginx/proxy.inc:ro" \
  -v "$PWD/deploy/local-edge/spa-headers.inc:/etc/nginx/spa-headers.inc:ro" \
  -v "$PWD/webapp/out:/srv/webapp:ro" \
  nginx:alpine
```

Two ports, on purpose:

- **<http://127.0.0.1:8081>** — the SPA at the root with `/api` and `/ws`
  proxied to Go. One origin, exactly the shape Cloudflare will serve: the
  export emits root-absolute asset paths, and the session cookie only travels
  because the two halves share an origin.
- **<http://127.0.0.1:8080>** — the old `frontend/`, against the same API, so
  the two can be used side by side while the rewrite proceeds.

The two upstreams stay reachable on their own ports (8000 FastAPI, 8090 Go) for
comparing the same request against both.

`docker rm -f hv-edge` to stop it. Nothing else depends on it.

## Keeping it honest

The `location` list in `nginx.conf` must track the routes registered in
`go/internal/httpapi/server.go`. A path that Go serves but the edge does not
list will silently keep being answered by Python, which looks like the cutover
working when it is not.
