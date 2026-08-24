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

Start the stack and the control plane first, then:

```sh
docker run -d --name hv-edge --restart unless-stopped \
  --network hidevideo-local_default -p 127.0.0.1:8080:8080 \
  -v "$PWD/deploy/local-edge/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "$PWD/deploy/local-edge/proxy.inc:/etc/nginx/proxy.inc:ro" \
  nginx:alpine
```

The app is then at <http://127.0.0.1:8080>. The two upstreams stay reachable on
their own ports (8000 FastAPI, 8090 Go) for comparing the same request against
both.

`docker rm -f hv-edge` to stop it. Nothing else depends on it.

## Keeping it honest

The `location` list in `nginx.conf` must track the routes registered in
`go/internal/httpapi/server.go`. A path that Go serves but the edge does not
list will silently keep being answered by Python, which looks like the cutover
working when it is not.
