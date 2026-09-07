import type { NextConfig } from "next";

/**
 * Static export, because there is no server here.
 *
 * Cloudflare Pages serves these files and the Go control plane on Fly answers
 * everything under /api and /ws, on the same hostname. That means no server
 * components, no route handlers and no image optimiser — every byte of data
 * comes from the API at runtime, from the browser, carrying the session cookie
 * that both halves already share.
 */
const config: NextConfig = {
  output: "export",

  // Directory-style URLs (/login/index.html) so a static host resolves them
  // without rewrite rules.
  trailingSlash: true,

  images: {
    // The optimiser needs a server; results are served from R2 through
    // presigned URLs anyway.
    unoptimized: true,
  },

  // The bundle is scanned for sensitive strings before deploy (see
  // scripts/check-bundle.mjs). Readable output makes that scan meaningful and
  // makes a production stack trace worth reading.
  productionBrowserSourceMaps: false,

  typescript: {
    // A type error must fail the build; this is the default, stated because
    // turning it off is a tempting shortcut.
    ignoreBuildErrors: false,
  },
};

export default config;
