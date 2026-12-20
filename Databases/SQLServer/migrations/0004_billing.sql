-- Subscriptions, seats, invoices, payments, credit wallets and metered usage.

CREATE TABLE billing.subscriptions (
    id                    UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_subscriptions PRIMARY KEY DEFAULT NEWID(),
    organization_id       UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_subscriptions_org REFERENCES tenancy.organizations(id),
    product_id            UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_subscriptions_product REFERENCES catalog.products(id),
    plan_id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_subscriptions_plan REFERENCES catalog.plans(id),
    status                VARCHAR(20)      NOT NULL CONSTRAINT DF_subscriptions_status DEFAULT 'active',
    seats                 INT              NOT NULL,
    billing_mode          VARCHAR(20)      NOT NULL,
    monthly_amount_paise  BIGINT           NOT NULL,
    currency              CHAR(3)          NOT NULL,
    price_snapshot_json   NVARCHAR(MAX)    NOT NULL,  -- the quote the customer accepted
    current_period_start  DATETIME2(3)     NOT NULL,
    current_period_end    DATETIME2(3)     NOT NULL,
    auto_renew            BIT              NOT NULL CONSTRAINT DF_subscriptions_renew DEFAULT 1,
    created_by            UNIQUEIDENTIFIER NULL CONSTRAINT FK_subscriptions_creator REFERENCES iam.users(id),
    created_at            DATETIME2(3)     NOT NULL CONSTRAINT DF_subscriptions_created DEFAULT SYSUTCDATETIME(),
    cancelled_at          DATETIME2(3)     NULL,
    CONSTRAINT CK_subscriptions_status CHECK (status IN ('active', 'past_due', 'cancelled')),
    CONSTRAINT CK_subscriptions_mode CHECK (billing_mode IN ('self_managed', 'owner_managed')),
    CONSTRAINT CK_subscriptions_seats CHECK (seats >= 1),
    CONSTRAINT CK_subscriptions_json CHECK (ISJSON(price_snapshot_json) = 1)
);
GO
-- A company holds at most one live subscription per product.
CREATE UNIQUE INDEX UX_subscriptions_live ON billing.subscriptions (organization_id, product_id) WHERE status <> 'cancelled';
GO

CREATE TABLE billing.seat_assignments (
    subscription_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_seats_subscription REFERENCES billing.subscriptions(id),
    user_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_seats_user REFERENCES iam.users(id),
    assigned_by      UNIQUEIDENTIFIER NULL,
    assigned_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_seats_assigned DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_seat_assignments PRIMARY KEY (subscription_id, user_id)
);
GO

CREATE TABLE billing.invoices (
    id               UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_invoices PRIMARY KEY DEFAULT NEWID(),
    invoice_number   VARCHAR(30)      NOT NULL,
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_invoices_org REFERENCES tenancy.organizations(id),
    subscription_id  UNIQUEIDENTIFIER NULL CONSTRAINT FK_invoices_subscription REFERENCES billing.subscriptions(id),
    kind             VARCHAR(20)      NOT NULL,
    currency         CHAR(3)          NOT NULL,
    subtotal_paise   BIGINT           NOT NULL,
    tax_paise        BIGINT           NOT NULL,
    total_paise      BIGINT           NOT NULL,
    status           VARCHAR(20)      NOT NULL CONSTRAINT DF_invoices_status DEFAULT 'open',
    lines_json       NVARCHAR(MAX)    NOT NULL,
    issued_at        DATETIME2(3)     NOT NULL CONSTRAINT DF_invoices_issued DEFAULT SYSUTCDATETIME(),
    paid_at          DATETIME2(3)     NULL,
    CONSTRAINT UQ_invoices_number UNIQUE (invoice_number),
    CONSTRAINT CK_invoices_kind CHECK (kind IN ('subscription', 'seats', 'credits')),
    CONSTRAINT CK_invoices_status CHECK (status IN ('open', 'paid', 'void')),
    CONSTRAINT CK_invoices_amounts CHECK (subtotal_paise >= 0 AND tax_paise >= 0 AND total_paise = subtotal_paise + tax_paise),
    CONSTRAINT CK_invoices_json CHECK (ISJSON(lines_json) = 1)
);
GO
CREATE INDEX IX_invoices_org ON billing.invoices (organization_id, issued_at DESC);
GO

CREATE TABLE billing.payments (
    id                  UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_payments PRIMARY KEY DEFAULT NEWID(),
    invoice_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_payments_invoice REFERENCES billing.invoices(id),
    provider            VARCHAR(30)      NOT NULL,
    provider_reference  VARCHAR(100)     NOT NULL,
    amount_paise        BIGINT           NOT NULL,
    status              VARCHAR(20)      NOT NULL,
    created_at          DATETIME2(3)     NOT NULL CONSTRAINT DF_payments_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_payments_status CHECK (status IN ('pending', 'succeeded', 'failed')),
    CONSTRAINT UQ_payments_reference UNIQUE (provider, provider_reference)
);
GO

CREATE TABLE billing.credit_wallets (
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_credit_wallets PRIMARY KEY CONSTRAINT FK_wallets_org REFERENCES tenancy.organizations(id),
    balance          BIGINT           NOT NULL CONSTRAINT DF_wallets_balance DEFAULT 0,  -- unallocated credits
    updated_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_wallets_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_wallets_balance CHECK (balance >= 0)
);
GO

-- Credits a company admin has handed to one user, and how many of them were spent.
CREATE TABLE billing.credit_allocations (
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_allocations_org REFERENCES tenancy.organizations(id),
    user_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_allocations_user REFERENCES iam.users(id),
    allocated        BIGINT           NOT NULL CONSTRAINT DF_allocations_allocated DEFAULT 0,
    consumed         BIGINT           NOT NULL CONSTRAINT DF_allocations_consumed DEFAULT 0,
    updated_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_allocations_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_credit_allocations PRIMARY KEY (organization_id, user_id),
    CONSTRAINT CK_allocations CHECK (allocated >= 0 AND consumed >= 0 AND consumed <= allocated)
);
GO

-- Append-only record of every credit movement (the wallet and allocations are its running totals).
CREATE TABLE billing.credit_ledger (
    id               BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_credit_ledger PRIMARY KEY,
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_ledger_org REFERENCES tenancy.organizations(id),
    user_id          UNIQUEIDENTIFIER NULL,
    delta            BIGINT           NOT NULL,
    wallet_after     BIGINT           NOT NULL,
    reason           VARCHAR(30)      NOT NULL,
    reference_id     VARCHAR(64)      NULL,
    actor_user_id    UNIQUEIDENTIFIER NULL,
    note             NVARCHAR(300)    NULL,
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_ledger_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_ledger_reason CHECK (reason IN ('plan_grant', 'purchase', 'owner_grant', 'allocate', 'reclaim', 'usage', 'adjustment'))
);
GO
CREATE INDEX IX_ledger_org ON billing.credit_ledger (organization_id, created_at DESC);
GO

CREATE TABLE billing.usage_events (
    id               BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_usage_events PRIMARY KEY,
    organization_id  UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_usage_org REFERENCES tenancy.organizations(id),
    user_id          UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_usage_user REFERENCES iam.users(id),
    product_key      VARCHAR(40)      NOT NULL,
    event_type       VARCHAR(30)      NOT NULL,
    model_name       NVARCHAR(80)     NULL,
    input_tokens     INT              NOT NULL CONSTRAINT DF_usage_in DEFAULT 0,
    output_tokens    INT              NOT NULL CONSTRAINT DF_usage_out DEFAULT 0,
    credits          BIGINT           NOT NULL CONSTRAINT DF_usage_credits DEFAULT 0,
    cost_paise       BIGINT           NOT NULL CONSTRAINT DF_usage_cost DEFAULT 0,
    metadata_json    NVARCHAR(MAX)    NULL,
    created_at       DATETIME2(3)     NOT NULL CONSTRAINT DF_usage_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_usage_type CHECK (event_type IN ('chat', 'tool', 'ingest', 'voice_stt', 'voice_tts', 'report', 'export')),
    CONSTRAINT CK_usage_json CHECK (metadata_json IS NULL OR ISJSON(metadata_json) = 1)
);
GO
CREATE INDEX IX_usage_org_time ON billing.usage_events (organization_id, created_at DESC) INCLUDE (user_id, credits, cost_paise);
GO
CREATE INDEX IX_usage_user_time ON billing.usage_events (user_id, created_at DESC);
GO
