import type { NextConfig } from "next";

// En-têtes de sécurité du frontend. Pas de CSP ici : Next.js en développement a besoin
// de scripts en ligne ; la CSP stricte est posée par l'API (backend/app/core/http_security.py).
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
