"use client";

/**
 * Where a job would run, kept honest while the form that describes it changes.
 *
 * The policy is asked, never modelled here. It answers with a route and the
 * reasons behind it, and both belong on screen before the person commits to a
 * GPU container — so this holds the latest answer, drops it the moment the
 * question changes, and never leaves a decision about a previous module
 * sitting above the submit button.
 */

import { useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  asRouteConflict,
  type ModuleId,
  type RequestedRoute,
  type RouteConflict,
  type RouteDecision,
} from "@/lib/api";
import type { ConfigValues } from "@/lib/schema";

/**
 * How quiet the form has to go before the policy is asked again.
 *
 * Without it every keystroke in a text or number field is a request: a session
 * lookup and a policy evaluation each, dozens in flight while one sentence is
 * typed, and — because a pending answer clears the panel — the recommendation
 * blinking back to "analisando" between every letter. Refreshing more often
 * would make it read as less trustworthy, not more.
 */
const QUIET_MS = 400;

export interface RouteRecommendation {
  /**
   * The policy's answer, or null while one is on its way. Never the previous
   * question's answer.
   */
  decision: RouteDecision | null;
  /**
   * Set when the answer was a refusal: this client cannot run the module where
   * it was asked to. `decision` carries the same reasons, so a caller that
   * only renders can ignore this one; a caller deciding whether to offer the
   * submit button cannot.
   */
  refusal: RouteConflict | null;
  loading: boolean;
  /** A failure to ask at all, which is not the same as being refused. */
  error: string | null;
}

const asking: RouteRecommendation = {
  decision: null,
  refusal: null,
  loading: true,
  error: null,
};

/**
 * Ask the policy about a module, and keep asking as the answer's inputs move.
 *
 * `values` is in the key even though the endpoint takes only the module and the
 * route. The panel this feeds sits directly above "Processar" and reads as a
 * statement about the job as configured; a config change makes it a statement
 * about a form that no longer exists, and the cheap fix — leaving it there
 * because the route probably has not changed — is exactly the stale answer this
 * screen must not show.
 */
export function useRouteRecommendation(
  moduleId: ModuleId | null,
  requestedRoute: RequestedRoute,
  values: ConfigValues,
): RouteRecommendation {
  const [state, setState] = useState<RouteRecommendation>(asking);

  // A fingerprint rather than the object: `values` is rebuilt on every render,
  // so an effect keyed on it would re-ask after any unrelated state change on
  // the page — a submit starting, a queued job arriving.
  const fingerprint = useMemo(() => JSON.stringify(values), [values]);

  useEffect(() => {
    if (moduleId === null) {
      setState({ decision: null, refusal: null, loading: false, error: null });
      return;
    }

    // Cleared before the request rather than when it lands. Whatever is on
    // screen answered the previous question, and one state object rather than
    // four flags is what makes "loading" and "no stale decision" the same
    // render.
    setState(asking);

    const attempt = new AbortController();
    const timer = setTimeout(() => {
      void api.recommendRoute(moduleId, requestedRoute, attempt.signal).then(
        (decision) => {
          if (attempt.signal.aborted) return;
          setState({ decision, refusal: null, loading: false, error: null });
        },
        (cause: unknown) => {
          if (attempt.signal.aborted) return;

          // A refusal is an answer, so it replaces the decision rather than
          // becoming an error: the reasons inside it are the only thing that
          // tells the person what to change.
          const refusal = asRouteConflict(cause);
          if (refusal !== null) {
            setState({ decision: refusal.decision, refusal, loading: false, error: null });
            return;
          }
          setState({
            decision: null,
            refusal: null,
            loading: false,
            error:
              cause instanceof ApiError ? cause.message : "Não foi possível avaliar a rota.",
          });
        },
      );
    }, QUIET_MS);

    return () => {
      clearTimeout(timer);
      attempt.abort();
    };
  }, [moduleId, requestedRoute, fingerprint]);

  return state;
}
