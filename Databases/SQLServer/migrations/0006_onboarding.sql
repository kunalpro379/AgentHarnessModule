-- Company applications: company profile, leadership contacts and interest survey.
-- A company starts as pending_verification; the product owner approves or rejects it
-- before it can buy plans.

ALTER TABLE tenancy.organizations DROP CONSTRAINT CK_org_status;
GO
ALTER TABLE tenancy.organizations ADD CONSTRAINT CK_org_status
    CHECK (status IN ('pending_verification', 'active', 'rejected', 'suspended', 'cancelled'));
GO

ALTER TABLE tenancy.organizations ADD
    application_number   VARCHAR(20)      NULL,
    legal_name           NVARCHAR(200)    NULL,
    registration_number  VARCHAR(40)      NULL,
    website              NVARCHAR(300)    NULL,
    company_size         VARCHAR(20)      NULL,
    annual_revenue_band  VARCHAR(20)      NULL,
    phone                VARCHAR(20)      NULL,
    address_line         NVARCHAR(300)    NULL,
    city                 NVARCHAR(80)     NULL,
    state_region         NVARCHAR(80)     NULL,
    postal_code          VARCHAR(12)      NULL,
    submitted_at         DATETIME2(3)     NULL,
    verified_at          DATETIME2(3)     NULL,
    verified_by          UNIQUEIDENTIFIER NULL CONSTRAINT FK_org_verifier REFERENCES iam.users(id),
    review_note          NVARCHAR(500)    NULL;
GO
CREATE UNIQUE INDEX UX_organizations_application ON tenancy.organizations (application_number) WHERE application_number IS NOT NULL;
GO
CREATE INDEX IX_organizations_status ON tenancy.organizations (status, submitted_at DESC);
GO

CREATE TABLE tenancy.organization_contacts (
    id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_org_contacts PRIMARY KEY DEFAULT NEWID(),
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_org_contacts_org REFERENCES tenancy.organizations(id),
    contact_role     VARCHAR(20)      NOT NULL,
    full_name        NVARCHAR(120)    NOT NULL,
    designation      NVARCHAR(80)     NULL,
    email            NVARCHAR(254)    NOT NULL,
    phone            VARCHAR(20)      NULL,
    linkedin_url     NVARCHAR(300)    NULL,
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_org_contacts_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_org_contacts_role CHECK (contact_role IN ('ceo', 'admin', 'billing', 'technical')),
    CONSTRAINT UQ_org_contacts_role UNIQUE (organization_id, contact_role)
);
GO

CREATE TABLE tenancy.onboarding_surveys (
    organization_id      UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_onboarding_surveys PRIMARY KEY
                         CONSTRAINT FK_surveys_org REFERENCES tenancy.organizations(id),
    products_json        NVARCHAR(MAX)    NOT NULL,
    features_json        NVARCHAR(MAX)    NOT NULL,
    expected_users       INT              NOT NULL,
    billing_preference   VARCHAR(20)      NOT NULL,
    primary_goal         NVARCHAR(500)    NULL,
    current_tools        NVARCHAR(500)    NULL,
    data_sources         NVARCHAR(500)    NULL,
    data_sensitivity     VARCHAR(20)      NOT NULL,
    timeline             VARCHAR(20)      NOT NULL,
    heard_from           NVARCHAR(120)    NULL,
    created_at           DATETIME2(3)     NOT NULL CONSTRAINT DF_surveys_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_surveys_products CHECK (ISJSON(products_json) = 1),
    CONSTRAINT CK_surveys_features CHECK (ISJSON(features_json) = 1),
    CONSTRAINT CK_surveys_users CHECK (expected_users >= 1),
    CONSTRAINT CK_surveys_billing CHECK (billing_preference IN ('self_managed', 'owner_managed')),
    CONSTRAINT CK_surveys_sensitivity CHECK (data_sensitivity IN ('public', 'internal', 'confidential', 'regulated')),
    CONSTRAINT CK_surveys_timeline CHECK (timeline IN ('now', '1_3_months', '3_6_months', 'exploring'))
);
GO
