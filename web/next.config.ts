import type { NextConfig } from "next";

const port = process.env.RESEARCH_API_PORT ?? "8000";
if (!/^\d{1,5}$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
  throw new Error("Invalid loopback API port");
}
const backend = `http://127.0.0.1:${port}`;

const config: NextConfig = {
  images: { unoptimized: true },
  devIndicators: false,
  agentRules: false,
  experimental: { agentUpgrade: false },
  async rewrites() {
    return [
      { source: "/api/desk/:path*", destination: `${backend}/desk/:path*` },
      { source: "/api/runs/:path*", destination: `${backend}/runs/:path*` },
      { source: "/api/filing-sets", destination: `${backend}/filing-sets` },
    ];
  },
};

export default config;
