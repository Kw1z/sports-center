-- A revoked generation must never become valid again through a supported SQL write.
CREATE FUNCTION public.protect_token_generation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.token_version<OLD.token_version THEN
  RAISE EXCEPTION 'Отозванную версию токенов восстанавливать нельзя';
 END IF;
 IF (NEW.password_hash IS DISTINCT FROM OLD.password_hash OR NEW.role_id IS DISTINCT FROM OLD.role_id)
    AND NEW.token_version=OLD.token_version THEN
  NEW.token_version:=OLD.token_version+1;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER protect_token_generation BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.protect_token_generation();
