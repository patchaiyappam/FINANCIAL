BEGIN;
-- Money Master solo play. Additive, repeatable, and independent of hosted games.
CREATE TABLE IF NOT EXISTS public.solo_control (
    id integer PRIMARY KEY CHECK (id=1),
    mode text NOT NULL CHECK (mode IN ('open','finish','paused'))
);
INSERT INTO public.solo_control VALUES (1,'paused') ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS public.solo_games (
    session_hash text PRIMARY KEY CHECK (length(session_hash)=64),
    revision integer NOT NULL DEFAULT 1,
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot)='object')
);
ALTER TABLE public.solo_control ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.solo_games ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.solo_control, public.solo_games FROM PUBLIC, anon, authenticated;
GRANT SELECT, UPDATE ON public.solo_control TO service_role;
GRANT SELECT, INSERT, UPDATE ON public.solo_games TO service_role;

-- Serialize the admin switch with saves. A stale tab cannot advance twice.
CREATE OR REPLACE FUNCTION public.save_solo_game(
    p_hash text, p_revision integer, p_snapshot jsonb
) RETURNS text LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
DECLARE access_mode text;
BEGIN
    SELECT mode INTO STRICT access_mode FROM public.solo_control WHERE id=1 FOR SHARE;
    IF access_mode='paused' THEN RETURN 'paused'; END IF;
    IF p_revision=0 THEN
        IF access_mode<>'open' THEN RETURN 'finish'; END IF;
        INSERT INTO public.solo_games(session_hash,snapshot)
            VALUES(p_hash,p_snapshot) ON CONFLICT DO NOTHING;
    ELSE
        UPDATE public.solo_games SET snapshot=p_snapshot,revision=revision+1
        WHERE session_hash=p_hash AND revision=p_revision
            AND snapshot->>'finished'='false';
    END IF;
    IF NOT FOUND THEN RETURN 'stale'; END IF;
    RETURN 'saved';
END;
$$;
REVOKE ALL ON FUNCTION public.save_solo_game(text,integer,jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_solo_game(text,integer,jsonb) TO service_role;
NOTIFY pgrst, 'reload schema';
COMMIT;
