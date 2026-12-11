import type { NextConfig } from "next";

// Slice A (ADR-018 proposed): the browser only ever talks to the web origin.
// /api/v1/* is proxied server-side to the API so the session cookie is
// first-party and no CORS surface is introduced. MOVA_API_BASE_URL is a
// server-only setting and is never exposed to the browser bundle.
const apiBaseUrl = (process.env.MOVA_API_BASE_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: "standalone",
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${apiBaseUrl}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
