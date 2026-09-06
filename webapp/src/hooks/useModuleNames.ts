"use client";

/**
 * What each module is called, for this account.
 *
 * The names are role-dependent — an admin is told a module is "Hide Video 1",
 * a regular user is told what it is for — and that decision belongs to the
 * server, which is why this asks rather than holds a table. It is also what
 * keeps the real technique names out of this bundle entirely; see
 * `scripts/check-bundle.mjs`.
 *
 * Failure is silent on purpose. A history row whose module has no name yet
 * still shows the file, the time and the status, which is most of what the row
 * is for; a screenful of error because a label lookup failed would be worse
 * than a row that is briefly missing one tag.
 */

import { useEffect, useState } from "react";
import type { ModuleId } from "@/lib/api";
import { fetchSchema } from "@/lib/schema";

export type ModuleNames = Partial<Record<ModuleId, string>>;

export function useModuleNames(): ModuleNames {
  const [names, setNames] = useState<ModuleNames>({});

  useEffect(() => {
    const controller = new AbortController();
    fetchSchema(controller.signal)
      .then((schema) => {
        const next: ModuleNames = {};
        for (const module of schema.modules) next[module.id] = module.name;
        setNames(next);
      })
      .catch(() => {
        // Aborted, offline, or a schema version this build does not know.
        // The rows render without their module tag.
      });
    return () => controller.abort();
  }, []);

  return names;
}
