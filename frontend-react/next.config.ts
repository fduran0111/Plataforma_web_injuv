import bundleAnalyzer from "@next/bundle-analyzer";
import type { NextConfig } from "next";

const api = new URL(process.env.NEXT_PUBLIC_API_URL?.trim() || "http://127.0.0.1:8000");

const nextConfig: NextConfig = {
  /** Next bloquea HMR cross-origin por defecto; permite abrir el dev server en 127.0.0.1. */
  allowedDevOrigins: ["127.0.0.1", "192.168.56.1"],
  /** Evita que Next tome como raíz un package-lock.json de una carpeta superior. */
  turbopack: { root: __dirname },
  images: {
    formats: ["image/avif", "image/webp"],
    // Next 16 bloquea las imágenes de la API local incluso con remotePatterns.
    dangerouslyAllowLocalIP: ["127.0.0.1", "localhost"].includes(api.hostname),
    remotePatterns: [
      { protocol: "https", hostname: "pub-dd30a1ee290d48068f7e4cef345d824d.r2.dev" },
      { protocol: api.protocol === "https:" ? "https" : "http", hostname: api.hostname, port: api.port },
    ],
  },
};

/** `npm run analyze` (o ANALYZE=true) genera el reporte de bundle en .next/analyze/. */
const withBundleAnalyzer = bundleAnalyzer({
  enabled: process.env.ANALYZE === "true" || process.env.npm_lifecycle_event === "analyze",
});

export default withBundleAnalyzer(nextConfig);
