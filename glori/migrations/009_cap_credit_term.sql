UPDATE clients SET max_months = 3 WHERE max_months > 3;
ALTER TABLE clients ADD CONSTRAINT clients_max_credit_term CHECK (max_months <= 3);
