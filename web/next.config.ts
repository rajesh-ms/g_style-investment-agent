import type { NextConfig } from "next";

const config: NextConfig = {
  devIndicators: false,
  agentRules: false,
  experimental: { agentUpgrade: false },
  async rewrites() {
    return [
      { source: "/api/runs/:path*", destination: "http://127.0.0.1:8000/runs/:path*" },
    ];
  },
};

export default config;
