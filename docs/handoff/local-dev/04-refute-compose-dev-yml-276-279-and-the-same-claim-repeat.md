# Refute: [compose.dev.yml:276-279 (and the same claim repeated at tests/test_dev_compose_contract.py:103-105)] The stated reason for publishing a fourt

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `aea09aead19c4b141`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 18
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-aea09aead19c4b141.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "real": true,
  "reasoning": "Confirmed by reading the files. compose.dev.yml:276-279 justifies `ports: [\"127.0.0.1:8090:8080\"]` with \"`/internal/*` is deliberately not routed through the edge\". But deploy/local-edge/nginx.conf:124, inside the `listen 8080;` server block (opened at line 64-65), contains `location /internal/ { proxy_pass http://go_control_plane; include /etc/nginx/proxy.inc; }`, and its own comment at 121-123 says the opposite: \"routed here so a local worker simulation has one address to talk to.\"\n\nThe routing is functional, not dead config: `location /internal/` is a prefix match that beats the block's catch-all `location /` at line 127; proxy.inc forwards Host verbatim; hv-go-api's ADVERSARIAL_VIDEO_ALLOWED_HOSTS is \"127.0.0.1,localhost\" (compose.dev.yml:293); and port 8080 is published on loopback by hv-edge (compose.dev.yml:370-372). So a hand-posted worker verdict to http://127.0.0.1:8080/internal/... with the bearer token reaches Go just as it does on :8090. The `listen 8081` SPA server (139-190) genuinely lacks any /internal/ location, so only the SPA-origin half of the comment is true. \"The edge\" plainly covers both listeners \u2014 compose.dev.yml describes hv-edge's two ports as the local stand-in for Cloudflare, and nginx.conf's header comment calls the whole file that.\n\nCorroborating that compose is the imprecise one: deploy/local-edge/README.md:211-213 states the same fact correctly \u2014 \"never through the SPA origin \u2014 `/internal/` is deliberately not routed there.\" The overbroad \"through the edge\" phrasing appears in three places, not two: compose.dev.yml:276-279, tests/test_dev_compose_contract.py:103-105, and docs/local-development.md:86 (\"the edge deliberately does not route it\"), a fourth instance the claim missed.\n\nTwo caveats that temper it rather than refute it. (1) The headline \"the stated reason for publishing a fourth host port is false\" overreaches: the comment's operative conclusion still holds \u2014 /internal/ is absent from the SPA origin, so an address that is not the SPA's is genuinely needed, and :8090 remains justified since 8080 is the legacy origin slated for removal. Only the middle premise is wrong. (2) As the claim itself concedes, there is no exposure change and no behavioral failure \u2014 both ports are loopback-bound. It is a comment/doc-accuracy defect: the file asserts a boundary that does not exist, and the location and line citations are accurate."
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
Try to REFUTE this claim about /Users/user/hidevideo. Read the actual files before answering.
Say real=true only if you can trace the failure yourself.

Where: compose.dev.yml:276-279 (and the same claim repeated at tests/test_dev_compose_contract.py:103-105)
Claim: The stated reason for publishing a fourth host port is false: /internal/* is routed through the edge.
Claimed failure: The comment justifying `ports: ["127.0.0.1:8090:8080"]` reads "Published because `/internal/*` is deliberately not routed through the edge — in production Beam reaches the Fly app directly — so posting a worker verdict by hand needs an address that is not the SPA's." deploy/local-edge/nginx.conf:124 contains `location /internal/ { proxy_pass http://go_control_plane; ... }` on the `listen 8080` server, and its own comment says the opposite: "routed here so a local worker simulation has one address to talk to." A reader auditing which surfaces are reachable from the host trusts the compose comment and concludes /internal/ is only on 8090, when it is on 8080 as well. No actual exposure — both ports are loopback-bound — but the boundary the file asserts does not exist.
````
