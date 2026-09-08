#!/usr/bin/env node
/**
 * Serve the static export to the browser tests, with the headers it deploys with.
 *
 * The last clause is the whole point. `out/_headers` is the file Cloudflare
 * Pages reads, and the Content-Security-Policy in it has no `unsafe-inline` and
 * a `script-src` naming the sha256 of every inline bootstrap this exact build
 * emitted. A test server that handed the files over without it would prove the
 * app boots under a policy nobody deploys — so this parses that file and
 * replays it, which turns a policy that blocks the bundle into a failing test
 * instead of a blank page in production.
 *
 * Content types come from an explicit table, and an extension that is not in it
 * is answered with 500 rather than guessed at. That is the shape of the incident
 * this suite exists for: a missing `mime.types` at the edge once served the
 * bundle as `application/octet-stream`, the browser refused to execute it,
 * nothing rendered, and every status-code check stayed green. Guessing here
 * would rebuild that failure inside the harness meant to catch it.
 *
 * Node's standard library only, deliberately: a test server is not worth a
 * dependency the bundle audit and the lockfile then have to carry.
 */

import { readFile, stat } from "node:fs/promises";
import { createServer } from "node:http";
import { dirname, extname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "out");
const PORT = Number(process.env["E2E_PORT"] ?? 4319);

/**
 * Everything the export actually contains, and nothing else.
 *
 * `application/javascript` rather than `text/javascript` for no reason beyond
 * both being correct; what matters is that it is a JavaScript type at all,
 * because a module script served as anything else is refused by the browser
 * without being run.
 */
const TYPES = new Map([
  [".html", "text/html; charset=utf-8"],
  [".js", "application/javascript; charset=utf-8"],
  [".mjs", "application/javascript; charset=utf-8"],
  [".css", "text/css; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".txt", "text/plain; charset=utf-8"],
  [".map", "application/json; charset=utf-8"],
  [".svg", "image/svg+xml"],
  [".png", "image/png"],
  [".jpg", "image/jpeg"],
  [".ico", "image/x-icon"],
  [".woff", "font/woff"],
  [".woff2", "font/woff2"],
]);

/**
 * The `_headers` rules, in file order.
 *
 * Cloudflare's format is a path pattern on a column-zero line and its headers
 * indented under it, with every matching rule applied and a later one winning
 * on a name it repeats. That is reproduced rather than approximated: the reason
 * this server exists is to serve the deployed headers, so a subset of them
 * would be a subtler version of not serving them at all.
 */
async function headerRules() {
  let source;
  try {
    source = await readFile(join(ROOT, "_headers"), "utf8");
  } catch {
    console.error(
      "e2e/serve: out/_headers is missing. Run `npm run build` first — the " +
        "suite asserts the deployed Content-Security-Policy, and without that " +
        "file there is nothing to assert.",
    );
    process.exit(1);
  }

  const rules = [];
  let current = null;
  for (const line of source.split("\n")) {
    if (line.trim() === "" || line.trimStart().startsWith("#")) continue;
    if (line.startsWith("/")) {
      current = { pattern: globToRegExp(line.trim()), headers: [] };
      rules.push(current);
      continue;
    }
    const colon = line.indexOf(":");
    if (current === null || colon < 0) continue;
    current.headers.push([line.slice(0, colon).trim(), line.slice(colon + 1).trim()]);
  }
  return rules;
}

/**
 * A Pages path pattern as a regular expression.
 *
 * `*` spans `/` here, because `/*` in that file is meant as "every path" and
 * anything narrower would silently drop the policy from every page below the
 * root — the one place a missing CSP would be least visible.
 */
function globToRegExp(pattern) {
  const escaped = pattern.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
  return new RegExp(`^${escaped}$`);
}

/** Where a request path lands in the export, or null if it escapes it. */
function locate(pathname) {
  // Directory-style URLs, matching `trailingSlash: true` in next.config.ts:
  // /login/ is out/login/index.html, and a static host resolves it without a
  // rewrite rule.
  const relative = pathname.endsWith("/") ? `${pathname}index.html` : pathname;
  const target = resolve(ROOT, `.${relative}`);
  // A `..` in the path is a traversal attempt rather than a mistake, and this
  // server is reachable from the machine it runs on.
  return target === ROOT || target.startsWith(ROOT + sep) ? target : null;
}

const rules = await headerRules();

const server = createServer((request, response) => {
  void respond(request, response).catch((cause) => {
    response.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
    response.end(String(cause));
  });
});

async function respond(request, response) {
  const url = new URL(request.url ?? "/", `http://127.0.0.1:${PORT}`);
  const file = locate(url.pathname);

  if (file === null) {
    response.writeHead(403).end();
    return;
  }

  let body;
  try {
    body = await readFile(file);
  } catch {
    // The export's own 404 page, so a wrong path in a test shows the app's
    // answer rather than this server's.
    const notFound = join(ROOT, "404.html");
    if (await exists(notFound)) {
      send(response, 404, notFound, await readFile(notFound), url.pathname);
      return;
    }
    response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
    response.end(`Not in the export: ${url.pathname}\n`);
    return;
  }

  send(response, 200, file, body, url.pathname);
}

function send(response, status, file, body, pathname) {
  const type = TYPES.get(extname(file).toLowerCase());
  if (type === undefined) {
    // Loud on purpose. An asset type nobody thought about is exactly how the
    // bundle came to be served as octet-stream, so it fails the request rather
    // than being answered with a guess.
    response.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
    response.end(
      `e2e/serve: no content type for ${extname(file)}. Add it to TYPES in ` +
        "e2e/serve.mjs — guessing is the failure this suite exists to catch.\n",
    );
    return;
  }

  const headers = { "Content-Type": type, "Content-Length": body.length };
  for (const rule of rules) {
    if (!rule.pattern.test(pathname)) continue;
    for (const [name, value] of rule.headers) headers[name] = value;
  }

  response.writeHead(status, headers);
  response.end(body);
}

async function exists(path) {
  try {
    await stat(path);
    return true;
  } catch {
    return false;
  }
}

server.listen(PORT, "127.0.0.1", () => {
  console.log(`e2e/serve: ${ROOT} on http://127.0.0.1:${PORT} with out/_headers applied`);
});
