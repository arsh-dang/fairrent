-- DECISION K1 (ADR-0010): keep the source's dwelling code next to the normalised dwelling_type, so a
-- later re-mapping is an in-place UPDATE in a numbered migration, never a reload.
-- The raw code cannot be recovered from dwelling_type (H and T both became 'house'), so this
-- migration refuses to run on a table that already has rows; clear it and reload instead.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM rent.nsw_bond_lodgements) THEN
        RAISE EXCEPTION 'rent.nsw_bond_lodgements is not empty: clear it and reload after migrating';
    END IF;
END
$$;

ALTER TABLE rent.nsw_bond_lodgements
    ADD COLUMN dwelling_code_raw text NOT NULL CHECK (dwelling_code_raw IN ('F', 'H', 'T', 'O'));

-- The mapping, written once in SQL as a guard: the loader's DWELLING dict must agree or the insert
-- fails and the load rolls back. A re-map = a migration that drops this, UPDATEs dwelling_type with
-- a CASE on dwelling_code_raw, and adds the new constraint (and the code's dict changes with it).
ALTER TABLE rent.nsw_bond_lodgements
    ADD CONSTRAINT nsw_bond_dwelling_map CHECK (
        (dwelling_code_raw, dwelling_type) IN
            (('F', 'unit'), ('H', 'house'), ('T', 'house'), ('O', 'other'))
    );
