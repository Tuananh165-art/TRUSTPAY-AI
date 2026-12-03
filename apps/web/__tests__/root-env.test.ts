import { describe, expect, it } from "vitest";
import { applyRootEnv } from "../src/lib/root-env";

describe("root environment for the web server", () => {
  it("loads only the settings web needs and preserves process overrides", () => {
    const target: Record<string, string | undefined> = { APP_ENV: "production" };
    applyRootEnv('APP_ENV=development\nAI_SERVICE_URL=http://127.0.0.1:8001\nSUPABASE_PUBLISHABLE_KEY=public-fixture\nDEEPSEEK_API_KEY=secret-fixture\n', target);
    expect(target.APP_ENV).toBe("production");
    expect(target.AI_SERVICE_URL).toBe("http://127.0.0.1:8001");
    expect(target.SUPABASE_PUBLISHABLE_KEY).toBe("public-fixture");
    expect(target.DEEPSEEK_API_KEY).toBeUndefined();
    expect(target.NEXT_PUBLIC_TRUSTPAY_PROFILE).toBe("hosted");
  });
});
