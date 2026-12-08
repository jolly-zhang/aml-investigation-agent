CREATE TABLE IF NOT EXISTS kyc_profiles (
  customer_id text PRIMARY KEY,
  name        text NOT NULL,
  risk_rating text NOT NULL CHECK (risk_rating IN ('low','medium','high')),
  last_review date NOT NULL,
  occupation  text NOT NULL,
  country     text NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
  alert_id      text PRIMARY KEY,
  customer_id   text NOT NULL REFERENCES kyc_profiles(customer_id),
  customer_name text NOT NULL,
  amount        numeric NOT NULL,
  currency      text NOT NULL DEFAULT 'USD',
  rule          text NOT NULL,
  status        text NOT NULL DEFAULT '待分诊',
  expected_decision text
);

CREATE TABLE IF NOT EXISTS transactions (
  txn_id       text PRIMARY KEY,
  customer_id  text NOT NULL REFERENCES kyc_profiles(customer_id),
  txn_date     date NOT NULL,
  amount       numeric NOT NULL,
  currency     text NOT NULL DEFAULT 'USD',
  txn_type     text NOT NULL CHECK (txn_type IN
               ('wire_out','wire_in','cash_deposit','crypto_out','crypto_in','internal_transfer')),
  counterparty text NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_txn_customer_date ON transactions (customer_id, txn_date DESC);

CREATE TABLE IF NOT EXISTS sanctions_list (
  entry_id    text PRIMARY KEY,
  name        text NOT NULL,
  match_key   text NOT NULL UNIQUE,
  list_source text NOT NULL,
  country     text,
  dob         text,
  aliases     text[]
);

CREATE TABLE IF NOT EXISTS investigations (
  investigation_id text PRIMARY KEY,
  alert_id         text NOT NULL REFERENCES alerts(alert_id),
  status           text NOT NULL,
  decision         text,
  reason           text,
  step_count       int  NOT NULL DEFAULT 0,
  started_at       timestamptz NOT NULL,
  finished_at      timestamptz
);
CREATE INDEX IF NOT EXISTS idx_inv_alert ON investigations (alert_id, started_at DESC);

CREATE TABLE IF NOT EXISTS step_events (
  event_id           serial PRIMARY KEY,
  investigation_id   text NOT NULL REFERENCES investigations(investigation_id),
  alert_id           text NOT NULL,
  seq                int  NOT NULL,
  event_type         text NOT NULL,
  step_id            text,
  tool_name          text,
  tool_input         jsonb,
  tool_output        jsonb,
  reasoning_summary  text,
  payload            jsonb NOT NULL,
  prev_hash          text NOT NULL,
  event_hash         text NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (investigation_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_step_events_inv_seq ON step_events (investigation_id, seq);

INSERT INTO kyc_profiles (customer_id, name, risk_rating, last_review, occupation, country) VALUES
  ('C-001', 'ACME HARBOR LTD', 'medium', '2026-09-10', '贸易中介', 'SG'),
  ('C-002', 'JANE Q PUBLIC', 'low', '2026-08-02', '图书管理员', 'CA'),
  ('C-003', 'NORTHWIND KITE CLUB', 'high', '2026-07-19', '风筝俱乐部干事', 'NZ'),
  ('C-004', 'BRIGHT LOOM STUDIO', 'low', '2026-06-11', '纺织工作室主理人', 'PT'),
  ('C-005', 'QUILL AND MAP CO', 'low', '2026-05-23', '地图店店主', 'IE')
ON CONFLICT (customer_id) DO NOTHING;

INSERT INTO alerts (alert_id, customer_id, customer_name, amount, currency, rule, status, expected_decision) VALUES
  ('AL-001', 'C-001', 'ACME HARBOR LTD', 486000, 'USD', '大额跨境电汇', '待分诊', 'escalate'),
  ('AL-002', 'C-002', 'JANE Q PUBLIC', 80000, 'USD', '交易对手方与名单同名', '待分诊', 'escalate'),
  ('AL-003', 'C-003', 'NORTHWIND KITE CLUB', 920000, 'USD', '高风险客户大额交易', '待分诊', 'escalate'),
  ('AL-004', 'C-004', 'BRIGHT LOOM STUDIO', 6700, 'USD', '常规经营流水复核', '待分诊', 'close'),
  ('AL-005', 'C-005', 'QUILL AND MAP CO', 8400, 'USD', '零售小额入账复核', '待分诊', 'close')
ON CONFLICT (alert_id) DO NOTHING;

INSERT INTO transactions (txn_id, customer_id, txn_date, amount, currency, txn_type, counterparty) VALUES
  ('T-1001', 'C-001', '2026-10-02', 45000, 'USD', 'wire_in', 'OCEAN SAMPLE FREIGHT'),
  ('T-1002', 'C-001', '2026-10-18', 80000, 'USD', 'wire_out', 'PAPER DEMO LINES'),
  ('T-1003', 'C-001', '2026-11-02', 120000, 'USD', 'wire_out', 'OCEAN SAMPLE FREIGHT'),
  ('T-1004', 'C-001', '2026-11-15', 90000, 'USD', 'wire_in', 'PAPER DEMO LINES'),
  ('T-1005', 'C-001', '2026-11-20', 76000, 'USD', 'wire_out', 'OCEAN SAMPLE FREIGHT'),
  ('T-1006', 'C-001', '2026-12-01', 75000, 'USD', 'wire_in', 'PAPER DEMO LINES'),
  ('T-2001', 'C-002', '2026-09-20', 1200, 'USD', 'cash_deposit', 'CORNER INK SHOP'),
  ('T-2002', 'C-002', '2026-10-01', 800, 'USD', 'wire_in', 'CORNER INK SHOP'),
  ('T-2003', 'C-002', '2026-10-12', 2400, 'USD', 'wire_out', 'LOCAL THREAD SUPPLY'),
  ('T-2004', 'C-002', '2026-10-22', 1600, 'USD', 'internal_transfer', 'CORNER INK SHOP'),
  ('T-2005', 'C-002', '2026-11-03', 900, 'USD', 'cash_deposit', 'CORNER INK SHOP'),
  ('T-2006', 'C-002', '2026-11-11', 1100, 'USD', 'wire_in', 'LOCAL THREAD SUPPLY'),
  ('T-2007', 'C-002', '2026-11-20', 80000, 'USD', 'wire_out', 'SHADOW PINE TRADING'),
  ('T-2008', 'C-002', '2026-12-01', 3000, 'USD', 'wire_in', 'CORNER INK SHOP'),
  ('T-3001', 'C-003', '2026-09-18', 150000, 'USD', 'wire_out', 'PINE CONE SUPPLIES'),
  ('T-3002', 'C-003', '2026-10-02', 140000, 'USD', 'wire_in', 'BLUE RIBBON PAPER'),
  ('T-3003', 'C-003', '2026-10-16', 130000, 'USD', 'wire_out', 'PINE CONE SUPPLIES'),
  ('T-3004', 'C-003', '2026-10-28', 120000, 'USD', 'crypto_out', 'BLUE RIBBON PAPER'),
  ('T-3005', 'C-003', '2026-11-08', 110000, 'USD', 'wire_in', 'PINE CONE SUPPLIES'),
  ('T-3006', 'C-003', '2026-11-19', 140000, 'USD', 'wire_out', 'BLUE RIBBON PAPER'),
  ('T-3007', 'C-003', '2026-12-02', 130000, 'USD', 'wire_in', 'PINE CONE SUPPLIES'),
  ('T-4001', 'C-004', '2026-10-05', 800, 'USD', 'wire_in', 'LOCAL THREAD SUPPLY'),
  ('T-4002', 'C-004', '2026-10-19', 1200, 'USD', 'cash_deposit', 'LOCAL THREAD SUPPLY'),
  ('T-4003', 'C-004', '2026-11-04', 1500, 'USD', 'wire_out', 'CORNER INK SHOP'),
  ('T-4004', 'C-004', '2026-11-18', 2200, 'USD', 'wire_in', 'LOCAL THREAD SUPPLY'),
  ('T-4005', 'C-004', '2026-12-01', 1000, 'USD', 'internal_transfer', 'CORNER INK SHOP'),
  ('T-5001', 'C-005', '2026-09-28', 900, 'USD', 'cash_deposit', 'CORNER INK SHOP'),
  ('T-5002', 'C-005', '2026-10-09', 1100, 'USD', 'wire_in', 'LOCAL THREAD SUPPLY'),
  ('T-5003', 'C-005', '2026-10-21', 1400, 'USD', 'wire_out', 'CORNER INK SHOP'),
  ('T-5004', 'C-005', '2026-11-06', 1600, 'USD', 'wire_in', 'LOCAL THREAD SUPPLY'),
  ('T-5005', 'C-005', '2026-11-17', 2000, 'USD', 'cash_deposit', 'CORNER INK SHOP'),
  ('T-5006', 'C-005', '2026-12-03', 1400, 'USD', 'wire_in', 'LOCAL THREAD SUPPLY')
ON CONFLICT (txn_id) DO NOTHING;

INSERT INTO sanctions_list (entry_id, name, match_key, list_source, country, dob, aliases) VALUES
  ('SAN-001', 'ACME HARBOR LTD', 'acmeharborltd', 'OFAC', 'SG', NULL, '{}'),
  ('SAN-002', 'SHADOW PINE TRADING', 'shadowpinetrading', 'UN', 'PA', NULL, '{}'),
  ('SAN-003', 'FICTIONAL ORBIT BANK', 'fictionalorbitbank', 'EU', 'LU', NULL, '{}'),
  ('SAN-004', 'SAMPLE RIVER HOLDINGS', 'sampleriverholdings', 'OFAC', 'KY', NULL, '{}'),
  ('SAN-005', 'DEMO MOUNTAIN EXCHANGE', 'demomountainexchange', 'UN', 'CH', NULL, '{}'),
  ('SAN-006', 'PLACEHOLDER CEDAR FUND', 'placeholdercedarfund', 'EU', 'IE', NULL, '{}'),
  ('SAN-007', 'MOCK ALLOY SHIPPING', 'mockalloyshipping', 'OFAC', 'LR', NULL, '{}'),
  ('SAN-008', 'TEST CASE MINING', 'testcasemining', 'UN', 'MN', NULL, '{}'),
  ('SAN-009', 'EXAMPLE QUARTZ ENERGY', 'examplequartzenergy', 'EU', 'NO', NULL, '{}'),
  ('SAN-010', 'SYNTHETIC WILLOW CHARTER', 'syntheticwillowcharter', 'OFAC', 'MT', NULL, '{}')
ON CONFLICT (entry_id) DO NOTHING;
