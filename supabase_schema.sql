-- ==============================================================================
-- WP STUDIO | SUPABASE CLOUD DATABASE SCHEMA
-- Run this script in your Supabase SQL Editor (https://supabase.com/dashboard)
-- ==============================================================================

-- 1. Create wp_studio_users table
CREATE TABLE IF NOT EXISTS public.wp_studio_users (
    user_id BIGINT PRIMARY KEY,
    username TEXT,
    credits INTEGER DEFAULT 20,
    tier TEXT DEFAULT 'Builder',
    custom_gemini_key TEXT,
    custom_openai_key TEXT,
    custom_claude_key TEXT,
    selected_model TEXT DEFAULT 'gemini-3.8-flash',
    selected_provider TEXT DEFAULT 'gemini',
    stories_created INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE public.wp_studio_users
    ADD COLUMN IF NOT EXISTS custom_openai_key TEXT,
    ADD COLUMN IF NOT EXISTS custom_claude_key TEXT,
    ADD COLUMN IF NOT EXISTS selected_provider TEXT DEFAULT 'gemini';

-- 2. Create wp_studio_jobs table
CREATE TABLE IF NOT EXISTS public.wp_studio_jobs (
    job_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT,
    source_input TEXT,
    source_title TEXT,
    transcript TEXT,
    culture TEXT DEFAULT 'Universal',
    style TEXT DEFAULT 'Stylised 3D',
    genre TEXT DEFAULT 'Action Thriller',
    timezone TEXT DEFAULT 'Africa/Lagos',
    length_tier TEXT DEFAULT 'Short',
    concepts_json JSONB,
    selected_concept_idx INTEGER,
    full_story_json JSONB,
    story_bible_pdf TEXT,
    scene_prompts_pdf TEXT,
    status TEXT DEFAULT 'draft',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 3. Create wp_studio_story_history table
CREATE TABLE IF NOT EXISTS public.wp_studio_story_history (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT,
    title TEXT,
    topic TEXT,
    style TEXT,
    genre TEXT,
    duration TEXT,
    pdf_path TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 4. Enable Row Level Security (RLS) but allow anon access for Bot/Service
ALTER TABLE public.wp_studio_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.wp_studio_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.wp_studio_story_history ENABLE ROW LEVEL SECURITY;

-- 5. Policies to allow read/write from anon key
CREATE POLICY "Allow public read/write to wp_studio_users" ON public.wp_studio_users FOR ALL USING (true) WITH CHECK (true);
CREATE POLICY "Allow public read/write to wp_studio_jobs" ON public.wp_studio_jobs FOR ALL USING (true) WITH CHECK (true);
CREATE POLICY "Allow public read/write to wp_studio_story_history" ON public.wp_studio_story_history FOR ALL USING (true) WITH CHECK (true);

-- 6. One-time web <-> Telegram pairing tokens
CREATE TABLE IF NOT EXISTS public.wp_studio_link_tokens (
    token TEXT PRIMARY KEY,
    web_user_id BIGINT NOT NULL,
    web_email TEXT,
    tg_user_id BIGINT,
    tg_username TEXT,
    tg_full_name TEXT,
    tg_avatar_data TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    expires_at TIMESTAMPTZ NOT NULL,
    verified_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.wp_studio_link_tokens
    ADD COLUMN IF NOT EXISTS tg_full_name TEXT,
    ADD COLUMN IF NOT EXISTS tg_avatar_data TEXT;

CREATE INDEX IF NOT EXISTS idx_wp_studio_link_tokens_web_user
    ON public.wp_studio_link_tokens (web_user_id, status);

ALTER TABLE public.wp_studio_link_tokens ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'wp_studio_link_tokens'
          AND policyname = 'Allow service read/write to wp_studio_link_tokens'
    ) THEN
        CREATE POLICY "Allow service read/write to wp_studio_link_tokens"
            ON public.wp_studio_link_tokens
            FOR ALL
            USING (true)
            WITH CHECK (true);
    END IF;
END
$$;

-- 7. Atomic credit adjustment RPC (locks row to prevent Web + Bot double-spend)
CREATE OR REPLACE FUNCTION public.adjust_wp_studio_credits(
    p_user_id BIGINT,
    p_delta INTEGER
)
RETURNS TABLE (
    applied BOOLEAN,
    new_credits INTEGER,
    tier TEXT,
    is_unlimited BOOLEAN
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_user RECORD;
    v_updated_credits INTEGER;
    v_updated_tier TEXT;
BEGIN
    SELECT u.user_id, u.credits, u.tier
    INTO v_user
    FROM public.wp_studio_users u
    WHERE u.user_id = p_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT FALSE, 0, NULL::TEXT, FALSE;
        RETURN;
    END IF;

    IF p_delta < 0 AND (
        COALESCE(v_user.credits, 0) >= 999999
        OR UPPER(TRIM(COALESCE(v_user.tier, ''))) = 'VIP'
    ) THEN
        RETURN QUERY SELECT TRUE, v_user.credits, v_user.tier, TRUE;
        RETURN;
    END IF;

    IF p_delta < 0 AND COALESCE(v_user.credits, 0) < ABS(p_delta) THEN
        RETURN QUERY SELECT FALSE, COALESCE(v_user.credits, 0), v_user.tier, FALSE;
        RETURN;
    END IF;

    UPDATE public.wp_studio_users
    SET credits = GREATEST(0, COALESCE(credits, 0) + p_delta),
        updated_at = now()
    WHERE user_id = p_user_id
    RETURNING credits, public.wp_studio_users.tier
    INTO v_updated_credits, v_updated_tier;

    RETURN QUERY SELECT TRUE, v_updated_credits, v_updated_tier, FALSE;
END;
$$;

-- 8. Ephemeral Render SQLite persistence tables (settings, CastLock, AdCraft history)
CREATE TABLE IF NOT EXISTS public.wp_studio_system_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.wp_studio_system_settings ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'wp_studio_system_settings'
          AND policyname = 'Allow service read/write to wp_studio_system_settings'
    ) THEN
        CREATE POLICY "Allow service read/write to wp_studio_system_settings"
            ON public.wp_studio_system_settings
            FOR ALL USING (true) WITH CHECK (true);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.wp_studio_cast_characters (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    name TEXT,
    age TEXT,
    gender TEXT,
    complexion TEXT,
    nose_type TEXT,
    hairstyle TEXT,
    custom_hairstyle TEXT,
    hair_color TEXT,
    body_size TEXT,
    height TEXT,
    expression TEXT,
    outfit_style TEXT,
    custom_outfit TEXT,
    background TEXT,
    lighting TEXT,
    art_style TEXT,
    purpose TEXT,
    reference_image_path TEXT,
    reference_instruction TEXT,
    vision_biometrics TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_wp_studio_cast_characters_user
    ON public.wp_studio_cast_characters (user_id, id DESC);

ALTER TABLE public.wp_studio_cast_characters ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'wp_studio_cast_characters'
          AND policyname = 'Allow service read/write to wp_studio_cast_characters'
    ) THEN
        CREATE POLICY "Allow service read/write to wp_studio_cast_characters"
            ON public.wp_studio_cast_characters
            FOR ALL USING (true) WITH CHECK (true);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.wp_studio_ugc_history (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    campaign_title TEXT,
    mode TEXT,
    brand_or_product TEXT,
    script_pdf_filename TEXT,
    prompts_pdf_filename TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_wp_studio_ugc_history_user
    ON public.wp_studio_ugc_history (user_id, id DESC);

ALTER TABLE public.wp_studio_ugc_history ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'wp_studio_ugc_history'
          AND policyname = 'Allow service read/write to wp_studio_ugc_history'
    ) THEN
        CREATE POLICY "Allow service read/write to wp_studio_ugc_history"
            ON public.wp_studio_ugc_history
            FOR ALL USING (true) WITH CHECK (true);
    END IF;
END
$$;
