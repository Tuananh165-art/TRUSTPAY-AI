import type { NextConfig } from "next";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { applyRootEnv } from "./src/lib/root-env";

const rootEnvPath = resolve(process.cwd(), "../../.env");
applyRootEnv(existsSync(rootEnvPath) ? readFileSync(rootEnvPath, "utf8") : "", process.env);

const nextConfig: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@trustpay/contracts"],
  poweredByHeader: false,
};

export default nextConfig;
