# Public module availability contract

The authenticated public runtime APIs currently expose coarse device resources
and route recommendations. They do not prove that every processor required by
an image mode is ready on the route that will execute the job. The detailed
capability inventory is intentionally administrator-only.

The public readiness contract below is implemented. The common-user interface
keeps `hide_image_1` and `hide_image_2` unavailable until this endpoint returns
an explicit `runnable: true`. Hardware, account entitlement, an installed model
filename, or a successful route recommendation alone are not proof that the
mode can run.

## Minimal backend contract

The backend exposes an authenticated, privacy-preserving response at
`GET /api/runtime/module-availability`:

```json
{
  "schema_version": 1,
  "modules": {
    "hide_image_1": {
      "runnable": true,
      "reason": "ready"
    },
    "hide_image_2": {
      "runnable": false,
      "reason": "temporarily_unavailable"
    }
  }
}
```

The contract is sufficient only if:

- `runnable` is true only after the backend has verified the required processor
  artifacts and runtime dependencies and, for distributed execution, both a
  ready worker and a fully configured secure dispatch bridge;
- unknown modules, stale worker state, partial inventories, timeouts, and
  inspection errors fail closed with `runnable: false`;
- `reason` is a bounded public enum such as `ready`,
  `temporarily_unavailable`, or `not_enabled`; and
- the response contains no model paths, worker identifiers, infrastructure
  details, exception text, or environment values, and is served with
  `Cache-Control: no-store`.

Once this contract is available, the frontend may enable a common-user image
card only for an explicit `runnable: true` response. A missing, malformed, or
failed response must leave the card unavailable.
