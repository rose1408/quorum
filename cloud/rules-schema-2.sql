-- Existing installs only (rules-schema.sql already has this column for new ones): timed exits for the US30 clock rules.
ALTER TABLE quorum_rule_signals ADD COLUMN exit_epoch INTEGER;
