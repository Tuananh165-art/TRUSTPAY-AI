# Media retention policy

Uploaded media becomes inaccessible at its `expires_at` time: the API returns `410 MEDIA_EXPIRED`, database-backed reads require an unexpired media row, and signed read URLs are bounded by the remaining TTL (at most 60 seconds). Physical object deletion is an at-least-once cleanup operation: failed deletes remain pending in Postgres and are retried by the cleanup loop every 30 seconds and on service startup.

This does not guarantee physical deletion within 24 hours if the application, database, or Supabase Storage is unavailable across the deadline. A failed Storage delete must not be acknowledged in Postgres. Once Storage is available, the pending row is retried. Supabase's documented bucket lifecycle policy only expires noncurrent object versions, requires versioning, and runs about once per day; it cannot independently expire the current media objects used by TrustPay. A hard physical-delete deadline therefore requires a storage provider or independently operated deletion service with a supported current-object TTL and an explicit outage SLA.

Until such an independent mechanism exists, describe the 24-hour limit as the access/retention window with physical purge retried after service recovery. Do not claim unconditional physical deletion by the deadline.
