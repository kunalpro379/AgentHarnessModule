-- What a company may use (granted by the product owner) and which roles get it
-- (assigned by the company admin, never beyond the company's grant), plus the audit trail.

CREATE TABLE governance.capabilities (
    capability_key  VARCHAR(80)    NOT NULL CONSTRAINT PK_capabilities PRIMARY KEY,
    kind            VARCHAR(20)    NOT NULL,
    name            NVARCHAR(120)  NOT NULL,
    description     NVARCHAR(500)  NOT NULL,
    risk            VARCHAR(20)    NOT NULL,
    config_json     NVARCHAR(MAX)  NULL,  -- e.g. MCP server transport/URL; never secrets
    status          VARCHAR(20)    NOT NULL CONSTRAINT DF_capabilities_status DEFAULT 'active',
    created_at      DATETIME2(3)   NOT NULL CONSTRAINT DF_capabilities_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_capabilities_kind CHECK (kind IN ('tool', 'mcp_server', 'internet', 'privacy', 'model')),
    CONSTRAINT CK_capabilities_risk CHECK (risk IN ('read', 'write', 'external', 'sensitive')),
    CONSTRAINT CK_capabilities_status CHECK (status IN ('active', 'retired')),
    CONSTRAINT CK_capabilities_json CHECK (config_json IS NULL OR ISJSON(config_json) = 1)
);
GO

CREATE TABLE governance.organization_capabilities (
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_org_caps_org REFERENCES tenancy.organizations(id),
    capability_key   VARCHAR(80)      NOT NULL CONSTRAINT FK_org_caps_cap REFERENCES governance.capabilities(capability_key),
    granted_by       UNIQUEIDENTIFIER NULL CONSTRAINT FK_org_caps_granter REFERENCES iam.users(id),
    granted_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_org_caps_granted DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_organization_capabilities PRIMARY KEY (organization_id, capability_key)
);
GO

CREATE TABLE governance.role_capabilities (
    role_id         UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_role_caps_role REFERENCES iam.roles(id) ON DELETE CASCADE,
    capability_key  VARCHAR(80)      NOT NULL CONSTRAINT FK_role_caps_cap REFERENCES governance.capabilities(capability_key),
    CONSTRAINT PK_role_capabilities PRIMARY KEY (role_id, capability_key)
);
GO

-- A company asks the product owner for a tool, MCP server or internet access.
CREATE TABLE governance.capability_requests (
    id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_capability_requests PRIMARY KEY DEFAULT NEWID(),
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_cap_requests_org REFERENCES tenancy.organizations(id),
    capability_key   VARCHAR(80)      NOT NULL CONSTRAINT FK_cap_requests_cap REFERENCES governance.capabilities(capability_key),
    note             NVARCHAR(500)    NULL,
    status           VARCHAR(20)      NOT NULL CONSTRAINT DF_cap_requests_status DEFAULT 'pending',
    requested_by     UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_cap_requests_user REFERENCES iam.users(id),
    decided_by       UNIQUEIDENTIFIER NULL,
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_cap_requests_created DEFAULT SYSUTCDATETIME(),
    decided_at       DATETIME2(3)     NULL,
    CONSTRAINT CK_cap_requests_status CHECK (status IN ('pending', 'approved', 'rejected'))
);
GO

CREATE TABLE audit.events (
    id               BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_audit_events PRIMARY KEY,
    occurred_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_audit_occurred DEFAULT SYSUTCDATETIME(),
    actor_user_id    UNIQUEIDENTIFIER NULL,
    organization_id  UNIQUEIDENTIFIER NULL,
    action           VARCHAR(80)      NOT NULL,
    target_type      VARCHAR(40)      NULL,
    target_id        VARCHAR(64)      NULL,
    decision         VARCHAR(10)      NOT NULL,
    ip_address       VARCHAR(45)      NULL,
    detail_json      NVARCHAR(MAX)    NULL,
    CONSTRAINT CK_audit_decision CHECK (decision IN ('allow', 'deny')),
    CONSTRAINT CK_audit_json CHECK (detail_json IS NULL OR ISJSON(detail_json) = 1)
);
GO
CREATE INDEX IX_audit_org_time ON audit.events (organization_id, occurred_at DESC);
GO
CREATE INDEX IX_audit_actor_time ON audit.events (actor_user_id, occurred_at DESC);
GO
