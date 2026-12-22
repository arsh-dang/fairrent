-- A run that expires undecided has its own final status (SPEC 3, DECISION K29, ADR-0005
-- Amendment 2): nobody rejected it.

ALTER TABLE checkpoints.runs DROP CONSTRAINT runs_status_check;
ALTER TABLE checkpoints.runs ADD CONSTRAINT runs_status_check CHECK (status IN (
    'running', 'awaiting_approval', 'approved', 'rejected_request', 'needs_clarification',
    'insufficient_data', 'rejected_by_human', 'expired', 'error'
));
