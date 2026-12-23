"""Rules that Postgres itself enforces, whatever the app does: separation, frozen documents, numbers, rights."""

from django.db import migrations

OWN_BUSINESS_ONLY = """
DO $$
DECLARE name text;
BEGIN
  FOREACH name IN ARRAY ARRAY['syncstate', 'profile', 'customer', 'taxrate', 'priceitem', 'document', 'documentline',
    'numbercounter', 'message', 'commandkey', 'purgedid', 'restorecheck', 'removalrequest'] LOOP
    name := 'paperwork_' || name;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', name);
    EXECUTE format($p$CREATE POLICY own_business ON %I
      USING (tenant_id = nullif(current_setting('app.tenant', true), '')::uuid)
      WITH CHECK (tenant_id = nullif(current_setting('app.tenant', true), '')::uuid)$p$, name);
  END LOOP;
END $$;
"""

# An issued document is deleted only with the whole business, and that step uses the table owner's account.
KEEP_ISSUED_EXACT = """
CREATE FUNCTION keep_issued_exact() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE may_change text[] := ARRAY['state', 'pdf_id', 'chased_on', 'version', 'change', 'updated_at'];
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'draft' THEN RAISE EXCEPTION 'a document starts as a draft'; END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.state <> 'draft' AND current_user <> (SELECT tableowner FROM pg_tables WHERE tablename = TG_TABLE_NAME)
    THEN RAISE EXCEPTION 'an issued document cannot be deleted'; END IF;
    RETURN OLD;
  END IF;
  IF OLD.state = 'draft' THEN
    IF NEW.state NOT IN ('draft', 'issued') THEN RAISE EXCEPTION 'a draft can only be issued'; END IF;
    IF NEW.state = 'issued' AND OLD.removed_at IS NOT NULL THEN
      RAISE EXCEPTION 'a removed draft cannot be issued';
    END IF;
    RETURN NEW;
  END IF;
  IF to_jsonb(NEW) - may_change IS DISTINCT FROM to_jsonb(OLD) - may_change THEN
    RAISE EXCEPTION 'an issued document cannot be changed';
  END IF;
  IF NEW.state <> OLD.state AND NOT (
    (OLD.kind = 'quote' AND (OLD.state, NEW.state) IN
      (('issued', 'accepted'), ('issued', 'declined'), ('accepted', 'invoiced'), ('accepted', 'issued'),
       ('declined', 'issued')))
    OR (OLD.kind = 'invoice' AND (OLD.state, NEW.state) IN
      (('issued', 'paid'), ('paid', 'issued'), ('issued', 'credited'), ('paid', 'credited')))
  ) THEN RAISE EXCEPTION 'a % cannot go from % to %', OLD.kind, OLD.state, NEW.state; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER keep_issued_exact BEFORE INSERT OR UPDATE OR DELETE ON paperwork_document
  FOR EACH ROW EXECUTE FUNCTION keep_issued_exact();

CREATE FUNCTION keep_issued_lines() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE paper uuid; its_state text; owner boolean;
BEGIN
  owner := current_user = (SELECT tableowner FROM pg_tables WHERE tablename = TG_TABLE_NAME);
  IF TG_OP = 'DELETE' AND owner THEN RETURN OLD; END IF;
  IF TG_OP = 'UPDATE' AND NEW.document_id <> OLD.document_id THEN
    RAISE EXCEPTION 'a line stays with its document';
  END IF;
  paper := CASE WHEN TG_OP = 'DELETE' THEN OLD.document_id ELSE NEW.document_id END;
  SELECT state INTO its_state FROM paperwork_document WHERE id = paper FOR SHARE;
  IF its_state IS DISTINCT FROM 'draft' THEN
    RAISE EXCEPTION 'the lines of an issued document cannot be changed';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER keep_issued_lines BEFORE INSERT OR UPDATE OR DELETE ON paperwork_documentline
  FOR EACH ROW EXECUTE FUNCTION keep_issued_lines();
"""

NUMBERS_ONLY_RISE = """
CREATE FUNCTION numbers_only_rise() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.next < OLD.next OR NEW.kind <> OLD.kind THEN RAISE EXCEPTION 'document numbers only go up'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER numbers_only_rise BEFORE UPDATE ON paperwork_numbercounter
  FOR EACH ROW EXECUTE FUNCTION numbers_only_rise();
"""

RIGHTS = """
GRANT SELECT, INSERT, UPDATE ON
  paperwork_syncstate, paperwork_profile, paperwork_numbercounter, paperwork_restorecheck,
  paperwork_removalrequest TO connector_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
  paperwork_customer, paperwork_taxrate, paperwork_priceitem, paperwork_document, paperwork_documentline,
  paperwork_message TO connector_app;
GRANT SELECT, INSERT, DELETE ON paperwork_commandkey, paperwork_purgedid TO connector_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO connector_app;
"""


class Migration(migrations.Migration):
    dependencies = [("paperwork", "0001_tables")]
    operations = [
        migrations.RunSQL(OWN_BUSINESS_ONLY, migrations.RunSQL.noop),
        migrations.RunSQL(KEEP_ISSUED_EXACT, migrations.RunSQL.noop),
        migrations.RunSQL(NUMBERS_ONLY_RISE, migrations.RunSQL.noop),
        migrations.RunSQL(RIGHTS, migrations.RunSQL.noop),
    ]
