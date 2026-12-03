# Supabase username sign-in design

## Decision

Keep Supabase Auth as the credential verifier. Accept either an email address or an explicitly provisioned username in the sign-in form; resolve a username to the Supabase Auth user only inside the server-side BFF. Never infer tenant, role, or membership from the alias.

## Resolution flow

1. Validate and normalize a username to lowercase ASCII `[a-z0-9._-]{3,32}`. Emails continue through the existing email/password flow.
2. Use a server-only Supabase service credential to query a private `public.user_login_aliases` mapping for the Auth user UUID. The mapping has a unique normalized username and a foreign key to `auth.users(id)` with `ON DELETE CASCADE`.
3. Use the same server-only credential with the Supabase Auth Admin API to obtain that user's canonical email. Keep the email and UUID inside the BFF.
4. Submit the canonical email and password to the existing Supabase password grant. Return the same generic authentication error for unknown aliases and bad passwords.
5. Verify the resulting access token through the existing backend session endpoint. The backend must derive the active membership, tenant and role from its membership store; the alias mapping grants no access by itself.

## Data and security rules

- Enable RLS on the mapping table and revoke table access from `anon` and `authenticated`; grant read access only to the server's service role. Do not add a public alias lookup RPC or return the canonical email to browser code.
- Provision and retire aliases through an administrative path only. User signup, self-service alias changes, account recovery by username and username enumeration are out of scope until separately designed.
- Rate-limit sign-in attempts at the trusted edge before enabling aliases. Use the same public error for unknown username, wrong password and inactive membership.
- Keep `SUPABASE_SERVICE_ROLE_KEY` in server-only runtime configuration. Never prefix it with `NEXT_PUBLIC_`, place it in browser bundles, or log it.
- Test uniqueness/case normalization, deleted Auth users, unavailable lookup, incorrect password, inactive membership, and cross-tenant membership using disposable accounts before enabling the form.

## Current status

The existing UI and BFF remain email/password only. The configured Supabase Auth settings endpoint returned HTTP 200 and reports password authentication enabled, but there is no provisioned test account or active membership available for this work. The current `.env` has no service-role key or database URL, so alias lookup and real membership verification cannot be enabled or proved yet. Do not accept arbitrary usernames until the mapping, server credential, provisioning path and tests exist.
