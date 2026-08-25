/**
 * Which addresses belong to the fake control plane.
 *
 * Its own module because two fixtures need the same answer and neither can
 * import the other. `support/api.ts` answers these paths; `support/strict.ts`
 * has to recognise them to tell a status a test asked for from a page that
 * failed to load. One of them owning the list and the other repeating it is
 * how the two drift apart — a path added to the router but not to the guard
 * would turn a deliberate 401 back into a failing test, months later, in
 * somebody else's spec.
 */

/**
 * Where the browser PUTs a part.
 *
 * Same origin, and that is not a shortcut. The export under test is built with
 * no `HIDEVIDEO_BUCKET_ORIGIN`, so `connect-src` is `'self'` alone and the
 * browser would refuse a real bucket URL before Playwright ever saw the
 * request — routing cannot intercept what the policy never sends. Which is the
 * deployed truth this states rather than works around: a production build that
 * forgets that variable cannot upload at all.
 */
export const BUCKET_PREFIX = "/e2e-bucket";

/** Anything the control plane would answer, and so anything the fixtures must. */
export function isControlPlane(pathname: string): boolean {
  return pathname.startsWith("/api/") || pathname.startsWith("/health/");
}

/** Those, plus the bucket — everything an answer is invented for. */
export function isFaked(pathname: string): boolean {
  return isControlPlane(pathname) || pathname.startsWith(BUCKET_PREFIX);
}
