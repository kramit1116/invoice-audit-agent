import type { NextConfig } from "next";

// Fixed at build time: the browser only ever talks to this server, which passes /api on.
const api = process.env.API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  agentRules: false, // do not write AGENTS.md into the repository
  devIndicators: false,
  compress: false, // compression would hold back live events
  reactStrictMode: true,
  rewrites: async () => [{ source: "/api/:path*", destination: `${api}/api/:path*` }],
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    },
  ],
};

export default config;
