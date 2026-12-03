-- Grant M2 table access to the constrained runtime role; RLS remains authoritative.
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.merchants,
    public.products,
    public.quotes,
    public.orders,
    public.order_items,
    public.tasks,
    public.reminders,
    public.media_assets,
    public.extracted_fields,
    public.idempotency_records
TO trustpay_runtime;
