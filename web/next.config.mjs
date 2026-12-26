/** @type {import('next').NextConfig} */
// Two build-time switches, used only by the one-container demo image (Dockerfile):
//   DAFTAR_STANDALONE=1     build a self-contained server (.next/standalone)
//   DAFTAR_API_INTERNAL=... send /api/* from this web server to the API inside the same container
const internal = process.env.DAFTAR_API_INTERNAL;
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  ...(process.env.DAFTAR_STANDALONE === "1" ? { output: "standalone" } : {}),
  ...(internal ? { experimental: { proxyTimeout: 120_000 }, async rewrites() { return [{ source: "/api/:path*", destination: `${internal}/api/:path*` }]; } } : {}),
};
export default nextConfig;
