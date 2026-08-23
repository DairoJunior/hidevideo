import type { NextConfig } from "next";

const apiOrigin = process.env.HIDEVIDEO_API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${apiOrigin}/api/:path*` },
      { source: "/ws/:path*", destination: `${apiOrigin}/ws/:path*` },
    ];
  },
};

export default nextConfig;
