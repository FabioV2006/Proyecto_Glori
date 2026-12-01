ALTER TABLE clients DROP CONSTRAINT clients_max_credit_term;
ALTER TABLE clients RENAME COLUMN max_months TO max_periods;
UPDATE clients SET max_periods = max_periods * 2;
ALTER TABLE clients ADD CONSTRAINT clients_max_credit_periods CHECK (max_periods <= 6);

ALTER TABLE sales ADD COLUMN period_count smallint;
ALTER TABLE sales ALTER COLUMN months DROP NOT NULL;
UPDATE sales SET period_count = (
    SELECT count(*) FROM installments WHERE installments.sale_id = sales.id
) WHERE mode = 'fortnightly';
ALTER TABLE sales ADD CONSTRAINT sales_fortnightly_term CHECK (
    (mode = 'fortnightly' AND period_count IS NOT NULL AND period_count > 0)
    OR (mode <> 'fortnightly' AND months IS NOT NULL AND period_count IS NULL)
);
