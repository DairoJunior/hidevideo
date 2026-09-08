"use client";

/**
 * What the browser tab says, for one screen.
 *
 * A `<title>` element rendered inside the component would be the idiomatic
 * React 19 answer, and it works — except on a route that prerenders, where the
 * layout's own metadata title is already in the head and the browser keeps the
 * first one it finds. The sign-in screen is exactly that route, so the two
 * mechanisms disagreed on the only page a signed-out person ever sees.
 *
 * Writing `document.title` wins on every route, prerendered or not, which is
 * worth more than the idiom: one mechanism, one place to look. The metadata
 * title in `layout.tsx` stays as the pre-hydration fallback.
 *
 * The specific half goes first — `useDocumentTitle("Painel Admin")` renders
 * "Painel Admin · HideVideo" — because a narrow tab is cut from the right.
 */

import { useEffect } from "react";

const PRODUCT = "HideVideo";

export function useDocumentTitle(name: string): void {
  useEffect(() => {
    document.title = `${name} · ${PRODUCT}`;
  }, [name]);
}
