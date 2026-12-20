-- FinKosh Finance Usecase: users/workspaces (fFinance_partners), dev credentials, portal accounts & settings.
-- The InvestmentZ referral tables (entitlements, clients, client map, portfolios, monthly metrics) were removed.
-- All tables use the fFinance_* prefix and optionally link to tenancy.organizations.

IF OBJECT_ID(N'dbo.fFinance_partners', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partners (
        id                 NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_partners PRIMARY KEY,
        organization_id    UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_partners_org REFERENCES tenancy.organizations(id),
        partner_code       NVARCHAR(32)     NOT NULL CONSTRAINT UQ_fFinance_partners_code UNIQUE,
        name               NVARCHAR(200)    NOT NULL,
        email              NVARCHAR(200)    NULL,
        role               NVARCHAR(32)     NOT NULL CONSTRAINT DF_fFinance_partners_role DEFAULT N'referral_partner'
                               CONSTRAINT CK_fFinance_partners_role CHECK (role IN (N'referral_partner')),
        status             NVARCHAR(32)     NOT NULL CONSTRAINT DF_fFinance_partners_status DEFAULT N'active'
                               CONSTRAINT CK_fFinance_partners_status CHECK (status IN (N'active', N'suspended', N'inactive')),
        nism_status        NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_partners_nism DEFAULT N'none'
                               CONSTRAINT CK_fFinance_partners_nism CHECK (nism_status IN (N'valid', N'expired', N'none')),
        nism_expiry        NVARCHAR(16)     NULL,
        preferred_language NVARCHAR(8)      NOT NULL CONSTRAINT DF_fFinance_partners_lang DEFAULT N'en'
                               CONSTRAINT CK_fFinance_partners_lang CHECK (preferred_language IN (N'en', N'hi')),
        segment            NVARCHAR(32)     NOT NULL CONSTRAINT DF_fFinance_partners_segment DEFAULT N'all_partners',
        created_at         FLOAT            NOT NULL,
        updated_at         FLOAT            NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_partners_org' AND object_id = OBJECT_ID(N'dbo.fFinance_partners'))
    CREATE INDEX IX_fFinance_partners_org ON dbo.fFinance_partners(organization_id, status);
GO

IF OBJECT_ID(N'dbo.fFinance_partner_credentials', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_credentials (
        id              NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_partner_credentials PRIMARY KEY,
        partner_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_cred_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        credential_type NVARCHAR(32)  NOT NULL CONSTRAINT CK_fFinance_cred_type CHECK (credential_type IN (N'dev_token', N'oidc_sub')),
        token_hash      NVARCHAR(128) NULL,
        oidc_sub        NVARCHAR(200) NULL,
        is_active       BIT           NOT NULL CONSTRAINT DF_fFinance_cred_active DEFAULT 1,
        expires_at      FLOAT         NULL,
        created_at      FLOAT         NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_fFinance_cred_token_hash' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_credentials'))
    CREATE UNIQUE INDEX UX_fFinance_cred_token_hash ON dbo.fFinance_partner_credentials(token_hash) WHERE token_hash IS NOT NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_fFinance_cred_oidc_sub' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_credentials'))
    CREATE UNIQUE INDEX UX_fFinance_cred_oidc_sub ON dbo.fFinance_partner_credentials(oidc_sub) WHERE oidc_sub IS NOT NULL;
GO

IF OBJECT_ID(N'dbo.fFinance_portal_accounts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_portal_accounts (
        id              NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_portal_accounts PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_pa_org REFERENCES tenancy.organizations(id),
        email           NVARCHAR(200)    NOT NULL CONSTRAINT UQ_fFinance_pa_email UNIQUE,
        password_hash   NVARCHAR(256)    NOT NULL,
        display_name    NVARCHAR(200)    NOT NULL,
        role            NVARCHAR(32)     NOT NULL CONSTRAINT CK_fFinance_pa_role CHECK (role IN (N'admin', N'referral_partner')),
        partner_id      NVARCHAR(64)     NULL     CONSTRAINT FK_fFinance_pa_partner REFERENCES dbo.fFinance_partners(id) ON DELETE SET NULL,
        status          NVARCHAR(32)     NOT NULL CONSTRAINT DF_fFinance_pa_status DEFAULT N'active'
                            CONSTRAINT CK_fFinance_pa_status CHECK (status IN (N'active', N'suspended', N'inactive')),
        last_login_at   FLOAT            NULL,
        created_at      FLOAT            NOT NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_partner_settings', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_settings (
        partner_id          NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_partner_settings PRIMARY KEY
                                          CONSTRAINT FK_fFinance_settings_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        custom_instructions NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_settings_instr DEFAULT N'',
        base_prompt_key     NVARCHAR(64)  NOT NULL CONSTRAINT DF_fFinance_settings_prompt DEFAULT N'balanced_copilot',
        response_style      NVARCHAR(32)  NOT NULL CONSTRAINT DF_fFinance_settings_style DEFAULT N'executive',
        preferred_language  NVARCHAR(8)   NOT NULL CONSTRAINT DF_fFinance_settings_lang DEFAULT N'en',
        auto_dream          BIT           NOT NULL CONSTRAINT DF_fFinance_settings_dream DEFAULT 1,
        rag_top_k           INT           NOT NULL CONSTRAINT DF_fFinance_settings_topk DEFAULT 4,
        updated_at          FLOAT         NOT NULL
    );
END;
GO
