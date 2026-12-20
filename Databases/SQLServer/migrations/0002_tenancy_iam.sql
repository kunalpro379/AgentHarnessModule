-- Companies, users, memberships, roles and permissions (two-level RBAC).
--   Platform scope:     the product owner (super admin) manages companies, catalog and grants.
--   Organization scope: a company admin manages their own users, roles and spend.

CREATE TABLE tenancy.organizations (
    id              UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_organizations PRIMARY KEY DEFAULT NEWID(),
    name            NVARCHAR(160)    NOT NULL,
    slug            VARCHAR(80)      NOT NULL,
    status          VARCHAR(20)      NOT NULL CONSTRAINT DF_org_status DEFAULT 'active',
    billing_mode    VARCHAR(20)      NOT NULL CONSTRAINT DF_org_billing_mode DEFAULT 'self_managed',
    industry        NVARCHAR(80)     NULL,
    country_code    CHAR(2)          NOT NULL CONSTRAINT DF_org_country DEFAULT 'IN',
    tax_id          VARCHAR(20)      NULL,
    contact_email   NVARCHAR(254)    NOT NULL,
    created_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_org_created DEFAULT SYSUTCDATETIME(),
    updated_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_org_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_organizations_slug UNIQUE (slug),
    CONSTRAINT CK_org_status CHECK (status IN ('active', 'suspended', 'cancelled')),
    -- self_managed: the company admin buys and allocates credits.
    -- owner_managed: the product owner grants credits and invoices the company.
    CONSTRAINT CK_org_billing_mode CHECK (billing_mode IN ('self_managed', 'owner_managed'))
);
GO

CREATE TABLE iam.users (
    id                    UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_users PRIMARY KEY DEFAULT NEWID(),
    email                 NVARCHAR(254)    NOT NULL,  -- stored lower-cased
    display_name          NVARCHAR(120)    NOT NULL,
    password_hash         VARCHAR(200)     NOT NULL,
    status                VARCHAR(20)      NOT NULL CONSTRAINT DF_users_status DEFAULT 'active',
    is_platform_user      BIT              NOT NULL CONSTRAINT DF_users_platform DEFAULT 0,
    must_change_password  BIT              NOT NULL CONSTRAINT DF_users_mcp DEFAULT 0,
    failed_login_count    INT              NOT NULL CONSTRAINT DF_users_failed DEFAULT 0,
    locked_until          DATETIME2(3)     NULL,
    last_login_at         DATETIME2(3)     NULL,
    password_changed_at   DATETIME2(3)     NOT NULL CONSTRAINT DF_users_pwchanged DEFAULT SYSUTCDATETIME(),
    created_at            DATETIME2(3)     NOT NULL CONSTRAINT DF_users_created DEFAULT SYSUTCDATETIME(),
    updated_at            DATETIME2(3)     NOT NULL CONSTRAINT DF_users_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_users_email UNIQUE (email),
    CONSTRAINT CK_users_status CHECK (status IN ('active', 'suspended', 'disabled')),
    CONSTRAINT CK_users_email_lower CHECK (email = LOWER(email))
);
GO

CREATE TABLE tenancy.memberships (
    id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_memberships PRIMARY KEY DEFAULT NEWID(),
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_memberships_org REFERENCES tenancy.organizations(id),
    user_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_memberships_user REFERENCES iam.users(id),
    status           VARCHAR(20)      NOT NULL CONSTRAINT DF_memberships_status DEFAULT 'active',
    job_title        NVARCHAR(80)     NULL,
    created_by       UNIQUEIDENTIFIER NULL CONSTRAINT FK_memberships_creator REFERENCES iam.users(id),
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_memberships_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_memberships_user UNIQUE (user_id),  -- one company per user account
    CONSTRAINT CK_memberships_status CHECK (status IN ('active', 'suspended'))
);
GO
CREATE INDEX IX_memberships_org ON tenancy.memberships (organization_id, status);
GO

CREATE TABLE iam.permissions (
    permission_key  VARCHAR(80)    NOT NULL CONSTRAINT PK_permissions PRIMARY KEY,
    scope           VARCHAR(16)    NOT NULL,
    category        VARCHAR(40)    NOT NULL,
    description     NVARCHAR(300)  NOT NULL,
    CONSTRAINT CK_permissions_scope CHECK (scope IN ('platform', 'organization'))
);
GO

CREATE TABLE iam.roles (
    id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_roles PRIMARY KEY DEFAULT NEWID(),
    organization_id  UNIQUEIDENTIFIER NULL CONSTRAINT FK_roles_org REFERENCES tenancy.organizations(id),
    role_key         VARCHAR(60)      NOT NULL,
    name             NVARCHAR(80)     NOT NULL,
    description      NVARCHAR(300)    NULL,
    scope            VARCHAR(16)      NOT NULL,
    is_system        BIT              NOT NULL CONSTRAINT DF_roles_system DEFAULT 0,
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_roles_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_roles_scope CHECK (scope IN ('platform', 'organization')),
    -- System roles are global templates; custom roles always belong to one company.
    CONSTRAINT CK_roles_owner CHECK ((is_system = 1 AND organization_id IS NULL) OR (is_system = 0 AND organization_id IS NOT NULL AND scope = 'organization'))
);
GO
CREATE UNIQUE INDEX UX_roles_system_key ON iam.roles (role_key) WHERE organization_id IS NULL;
GO
CREATE UNIQUE INDEX UX_roles_org_key ON iam.roles (organization_id, role_key) WHERE organization_id IS NOT NULL;
GO

CREATE TABLE iam.role_permissions (
    role_id         UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_role_permissions_role REFERENCES iam.roles(id) ON DELETE CASCADE,
    permission_key  VARCHAR(80)      NOT NULL CONSTRAINT FK_role_permissions_perm REFERENCES iam.permissions(permission_key),
    CONSTRAINT PK_role_permissions PRIMARY KEY (role_id, permission_key)
);
GO

CREATE TABLE iam.user_roles (
    user_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_user_roles_user REFERENCES iam.users(id),
    role_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_user_roles_role REFERENCES iam.roles(id) ON DELETE CASCADE,
    organization_id  UNIQUEIDENTIFIER NULL CONSTRAINT FK_user_roles_org REFERENCES tenancy.organizations(id),
    granted_by       UNIQUEIDENTIFIER NULL,
    granted_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_user_roles_granted DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_user_roles PRIMARY KEY (user_id, role_id)
);
GO

-- Server-side sessions: the cookie carries a signed token whose id must exist here and be
-- unrevoked, so logout, suspension and password changes take effect immediately.
CREATE TABLE iam.sessions (
    id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_sessions PRIMARY KEY,
    user_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_sessions_user REFERENCES iam.users(id),
    organization_id  UNIQUEIDENTIFIER NULL,
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_sessions_created DEFAULT SYSUTCDATETIME(),
    expires_at       DATETIME2(3)     NOT NULL,
    revoked_at       DATETIME2(3)     NULL,
    ip_address       VARCHAR(45)      NULL,
    user_agent       NVARCHAR(300)    NULL
);
GO
CREATE INDEX IX_sessions_user ON iam.sessions (user_id, revoked_at);
GO
