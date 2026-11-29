import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@trustpay/contracts"],
  poweredByHeader: false,
};

export default nextConfig;
