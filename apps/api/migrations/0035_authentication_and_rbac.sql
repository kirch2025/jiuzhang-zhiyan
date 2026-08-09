CREATE TABLE IF NOT EXISTS app_role (
    code text PRIMARY KEY,
    name text NOT NULL,
    description text NOT NULL,
    permissions jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO app_role(code, name, description, permissions)
VALUES
    ('system_admin', '系统管理员', '管理用户、配置、数据、研究与审计', '["*"]'::jsonb),
    ('quant_researcher', '量化研究员', '查看可信数据并执行受控研究与AI任务', '["research.read","research.execute","ai.execute"]'::jsonb),
    ('data_admin', '数据管理员', '管理数据同步、自动任务并查看研究数据', '["research.read","data.manage","automation.manage"]'::jsonb),
    ('auditor', '审计只读', '只读查看研究结果和审计证据', '["research.read","audit.read"]'::jsonb)
ON CONFLICT (code) DO UPDATE
SET name=excluded.name,
    description=excluded.description,
    permissions=excluded.permissions,
    updated_at=clock_timestamp();

CREATE TABLE IF NOT EXISTS app_user (
    id uuid PRIMARY KEY,
    username text NOT NULL,
    display_name text NOT NULL,
    password_hash text NOT NULL,
    role_code text NOT NULL REFERENCES app_role(code),
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disabled')),
    must_change_password boolean NOT NULL DEFAULT true,
    failed_login_attempts integer NOT NULL DEFAULT 0 CHECK (failed_login_attempts >= 0),
    locked_until timestamptz,
    password_changed_at timestamptz,
    last_login_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE UNIQUE INDEX IF NOT EXISTS app_user_username_lower_idx
    ON app_user(lower(username));

CREATE TABLE IF NOT EXISTS app_session (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    token_hash char(64) NOT NULL UNIQUE,
    csrf_token_hash char(64) NOT NULL,
    client_host text,
    user_agent text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);

CREATE INDEX IF NOT EXISTS app_session_user_active_idx
    ON app_session(user_id, expires_at DESC)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS auth_audit_event (
    id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor_user_id uuid REFERENCES app_user(id) ON DELETE SET NULL,
    username text,
    action text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('succeeded', 'failed', 'denied')),
    client_host text,
    user_agent text,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS auth_audit_event_occurred_idx
    ON auth_audit_event(occurred_at DESC);

CREATE INDEX IF NOT EXISTS auth_audit_event_actor_idx
    ON auth_audit_event(actor_user_id, occurred_at DESC);
