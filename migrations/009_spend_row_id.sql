-- Each reservation gets its own id, so settling one job never overwrites the amount an earlier,
-- dead job of the same run still holds (SPEC 9, ADR-0017). 007 had no way to tell rows apart.

ALTER TABLE checkpoints.spend ADD COLUMN id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY;
