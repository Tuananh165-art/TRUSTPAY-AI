-- Only the server uploads/signs media; authenticated users can read their own live objects.
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES ('trustpay-private-media', 'trustpay-private-media', false, 10485760,
    ARRAY['audio/wav','audio/webm','audio/ogg','audio/mpeg','audio/mp4','image/png','image/jpeg','image/webp'])
ON CONFLICT (id) DO UPDATE SET public = false,
    file_size_limit = EXCLUDED.file_size_limit, allowed_mime_types = EXCLUDED.allowed_mime_types;

CREATE FUNCTION public.tp_can_read_media_blob(object_path text)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.media_assets m
        JOIN public.memberships ms ON ms.tenant_id = m.tenant_id AND ms.user_id = m.user_id
        WHERE m.storage_path = object_path
          AND m.tenant_id = (auth.jwt()->'app_metadata'->>'tenant_id')
          AND m.user_id = (auth.jwt()->>'sub') AND ms.status = 'active'
          AND m.expires_at > now() AND m.deleted_at IS NULL
    );
$$;
REVOKE ALL ON FUNCTION public.tp_can_read_media_blob(text) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.tp_can_read_media_blob(text) TO authenticated;

CREATE POLICY trustpay_private_media_read ON storage.objects FOR SELECT TO authenticated
USING (
    bucket_id = 'trustpay-private-media'
    AND (storage.foldername(name))[1] = (auth.jwt()->'app_metadata'->>'tenant_id')
    AND (storage.foldername(name))[2] = (auth.jwt()->>'sub')
    AND public.tp_can_read_media_blob(name)
);

ALTER TABLE public.media_assets ADD COLUMN blob_deleted_at timestamptz;

-- Sweep one minute early to allow the 30-second worker cadence before the TTL deadline.
CREATE FUNCTION public.tp_expired_media_blobs()
RETURNS TABLE (id text, storage_path text)
LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$
    SELECT m.id, m.storage_path FROM public.media_assets m
    WHERE m.blob_deleted_at IS NULL AND (m.expires_at <= now() + interval '1 minute' OR m.deleted_at IS NOT NULL)
    ORDER BY m.expires_at LIMIT 100;
$$;
CREATE FUNCTION public.tp_ack_media_blob_deleted(media_id text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$
    UPDATE public.media_assets SET blob_deleted_at = now(), deleted_at = coalesce(deleted_at, now())
    WHERE id = media_id AND (expires_at <= now() + interval '1 minute' OR deleted_at IS NOT NULL);
$$;
REVOKE ALL ON FUNCTION public.tp_expired_media_blobs() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.tp_ack_media_blob_deleted(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.tp_expired_media_blobs() TO trustpay_runtime;
GRANT EXECUTE ON FUNCTION public.tp_ack_media_blob_deleted(text) TO trustpay_runtime;

CREATE FUNCTION public.tp_delete_owned_media(media_id text)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$
    WITH deleted AS (
        UPDATE public.media_assets m SET deleted_at = now()
        WHERE m.id = media_id AND m.tenant_id = public.tp_current_tenant_id()
          AND m.user_id = public.tp_current_user_id()
          AND EXISTS (SELECT 1 FROM public.memberships ms WHERE ms.tenant_id = m.tenant_id
                      AND ms.user_id = m.user_id AND ms.status = 'active')
        RETURNING m.id
    ) SELECT EXISTS (SELECT 1 FROM deleted);
$$;
REVOKE ALL ON FUNCTION public.tp_delete_owned_media(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.tp_delete_owned_media(text) TO trustpay_runtime;
