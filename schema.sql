-- Face Attendance — Database Schema (SCHEMA.md)
-- PostgreSQL 17 + pgvector 0.8. Jalankan sekali: psql $DATABASE_URL -f schema.sql

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- ============ users ============
CREATE TABLE IF NOT EXISTS users (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name         TEXT NOT NULL,
  email        TEXT UNIQUE NOT NULL,
  role         TEXT NOT NULL DEFAULT 'staff'
               CHECK (role IN ('superadmin', 'admin', 'staff')),
  dept         TEXT,
  avatar_url   TEXT,
  is_active    BOOLEAN NOT NULL DEFAULT true,
  password     TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_users_email     ON users (email) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_users_dept      ON users (dept)  WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_users_is_active ON users (is_active);
CREATE INDEX IF NOT EXISTS idx_users_name_trgm ON users USING gin (name gin_trgm_ops);

-- ============ embeddings ============
CREATE TABLE IF NOT EXISTS embeddings (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  vector       BYTEA NOT NULL,
  vector_pg    VECTOR(512),
  photo_count  INT NOT NULL DEFAULT 0,
  model        TEXT NOT NULL DEFAULT 'buffalo_l',
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT one_embedding_per_user UNIQUE (user_id)
);

CREATE INDEX IF NOT EXISTS idx_embeddings_vector
  ON embeddings USING ivfflat (vector_pg vector_cosine_ops) WITH (lists = 100);

-- ============ sessions ============
CREATE TABLE IF NOT EXISTS sessions (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name         TEXT NOT NULL,
  type         TEXT NOT NULL CHECK (type IN ('checkin', 'checkout')),
  start_at     TIMESTAMPTZ NOT NULL,
  end_at       TIMESTAMPTZ NOT NULL,
  dept         TEXT,
  created_by   UUID NOT NULL REFERENCES users(id),
  is_active    BOOLEAN NOT NULL DEFAULT true,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_sessions_active ON sessions (is_active, start_at, end_at);
CREATE INDEX IF NOT EXISTS idx_sessions_dept   ON sessions (dept) WHERE dept IS NOT NULL;

-- ============ logs (immutable) ============
CREATE TABLE IF NOT EXISTS logs (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id        UUID NOT NULL REFERENCES users(id),
  session_id     UUID NOT NULL REFERENCES sessions(id),
  status         TEXT NOT NULL CHECK (status IN ('present', 'late', 'absent')),
  confidence     FLOAT NOT NULL,
  snapshot_hash  TEXT NOT NULL,
  device_id      TEXT,
  ip             INET,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_logs_user_id    ON logs (user_id);
CREATE INDEX IF NOT EXISTS idx_logs_session_id ON logs (session_id);
CREATE INDEX IF NOT EXISTS idx_logs_created_at ON logs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_date       ON logs (DATE(created_at));
CREATE UNIQUE INDEX IF NOT EXISTS idx_logs_unique_per_session ON logs (user_id, session_id);

-- ============ audit (append-only) ============
CREATE TABLE IF NOT EXISTS audit (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  actor_id     UUID REFERENCES users(id),
  action       TEXT NOT NULL,
  target_type  TEXT,
  target_id    UUID,
  result       TEXT NOT NULL CHECK (result IN ('success', 'fail', 'spoof', 'error')),
  reason       TEXT,
  ip           INET,
  device_id    TEXT,
  user_agent   TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_actor_id   ON audit (actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_action     ON audit (action);
CREATE INDEX IF NOT EXISTS idx_audit_created_at ON audit (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_result     ON audit (result);

-- ============ tokens (refresh token rotation) ============
CREATE TABLE IF NOT EXISTS tokens (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash   TEXT NOT NULL UNIQUE,
  expires_at   TIMESTAMPTZ NOT NULL,
  revoked_at   TIMESTAMPTZ,
  ip           INET,
  user_agent   TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tokens_user_id    ON tokens (user_id);
CREATE INDEX IF NOT EXISTS idx_tokens_expires_at ON tokens (expires_at);

-- ============ trigger updated_at ============
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS set_updated_at ON users;
CREATE TRIGGER set_updated_at BEFORE UPDATE ON users
FOR EACH ROW EXECUTE FUNCTION update_updated_at();

DROP TRIGGER IF EXISTS set_updated_at ON embeddings;
CREATE TRIGGER set_updated_at BEFORE UPDATE ON embeddings
FOR EACH ROW EXECUTE FUNCTION update_updated_at();

DROP TRIGGER IF EXISTS set_updated_at ON sessions;
CREATE TRIGGER set_updated_at BEFORE UPDATE ON sessions
FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ============ seed ============
-- Superadmin default: admin@face-attendance.com / admin123 (GANTI di production!)
INSERT INTO users (name, email, role, password, is_active)
VALUES (
  'Super Admin',
  'admin@face-attendance.com',
  'superadmin',
  '$2b$12$asrL1P6dRPuyVS10D4Eeyueezx1GEhFwJC6CgsXnRFp0XNxau3KYO',
  true
)
ON CONFLICT (email) DO NOTHING;

-- Sesi default hari ini: check-in pagi 07:00–09:00
INSERT INTO sessions (name, type, start_at, end_at, created_by)
SELECT
  'Check-in Pagi',
  'checkin',
  NOW()::date + '07:00'::time,
  NOW()::date + '09:00'::time,
  id
FROM users WHERE email = 'admin@face-attendance.com'
ON CONFLICT DO NOTHING;
