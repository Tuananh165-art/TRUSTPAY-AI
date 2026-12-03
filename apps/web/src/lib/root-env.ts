import { parseEnv } from "node:util";

const WEB_ENV = ["APP_ENV", "AI_SERVICE_URL", "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"] as const;

export function applyRootEnv(source: string, target: Record<string, string | undefined>): void {
  const values = parseEnv(source);
  for (const key of WEB_ENV) {
    if (target[key] === undefined && values[key] !== undefined) target[key] = values[key];
  }
  if (target.NEXT_PUBLIC_TRUSTPAY_PROFILE === undefined) {
    target.NEXT_PUBLIC_TRUSTPAY_PROFILE = ["development", "test"].includes(target.APP_ENV || "") ? "demo" : "hosted";
  }
}
