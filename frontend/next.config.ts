import type { NextConfig } from "next";

// The browser calls /api/* on this site; Next.js forwards it to the FastAPI backend (D-181).
// Same origin means the HttpOnly refresh cookie is first-party and no CORS is needed.
const BACKEND_URL = process.env.BACKEND_URL ?? process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  devIndicators: false,        // the studio shows no development badge (friend test A5)
  // Sharing through a tunnel (D-256): the studio's dev server accepts requests from these addresses.
  allowedDevOrigins: ["*.trycloudflare.com", "*.ngrok-free.app"],
  partialPrefetching: true,
  experimental: {
    // An agent step can take up to about a minute (model calls with retries); the default is 30 s.
    proxyTimeout: 180_000,
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
