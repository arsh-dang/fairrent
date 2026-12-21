-- DECISION K16 (ADR-0014), after review of 004: a suburb whose overlaps are all under the sliver
-- tolerance keeps its single largest overlap, so the stored area is only required to be positive;
-- and the name lookup filters on name_key alone, so the index is on name_key.
ALTER TABLE rent.suburb_postcode DROP CONSTRAINT IF EXISTS suburb_postcode_area_m2_check;
ALTER TABLE rent.suburb_postcode ADD CONSTRAINT suburb_postcode_area_m2_check CHECK (area_m2 > 0);
DROP INDEX IF EXISTS rent.suburb_postcode_name;
CREATE INDEX IF NOT EXISTS suburb_postcode_name ON rent.suburb_postcode (name_key);
