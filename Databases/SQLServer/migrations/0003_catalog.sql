-- Product catalog and dynamic pricing, managed by the product owner.
-- Money is stored in paise (BIGINT) so no amount is ever a float.
--
-- Monthly price of a subscription =
--     plan.base_price_paise
--   + seats x seat price (the highest plan_seat_tiers row with min_seats <= seats,
--                         else plan.seat_price_paise)
-- Credits granted per month = seats x plan.included_credits_per_seat.

CREATE TABLE catalog.products (
    id           UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_products PRIMARY KEY DEFAULT NEWID(),
    product_key  VARCHAR(40)      NOT NULL,
    name         NVARCHAR(120)    NOT NULL,
    tagline      NVARCHAR(200)    NULL,
    description  NVARCHAR(2000)   NULL,
    status       VARCHAR(20)      NOT NULL CONSTRAINT DF_products_status DEFAULT 'draft',
    sort_order   INT              NOT NULL CONSTRAINT DF_products_sort DEFAULT 100,
    created_at   DATETIME2(3)     NOT NULL CONSTRAINT DF_products_created DEFAULT SYSUTCDATETIME(),
    updated_at   DATETIME2(3)     NOT NULL CONSTRAINT DF_products_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_products_key UNIQUE (product_key),
    CONSTRAINT CK_products_status CHECK (status IN ('draft', 'active', 'retired'))
);
GO

CREATE TABLE catalog.features (
    feature_key  VARCHAR(60)    NOT NULL CONSTRAINT PK_features PRIMARY KEY,
    name         NVARCHAR(120)  NOT NULL,
    description  NVARCHAR(500)  NOT NULL,
    audience     VARCHAR(20)    NOT NULL,  -- who uses it inside a company
    category     VARCHAR(40)    NOT NULL,
    sort_order   INT            NOT NULL CONSTRAINT DF_features_sort DEFAULT 100,
    CONSTRAINT CK_features_audience CHECK (audience IN ('admin', 'member'))
);
GO

CREATE TABLE catalog.product_features (
    product_id   UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_product_features_product REFERENCES catalog.products(id) ON DELETE CASCADE,
    feature_key  VARCHAR(60)      NOT NULL CONSTRAINT FK_product_features_feature REFERENCES catalog.features(feature_key),
    CONSTRAINT PK_product_features PRIMARY KEY (product_id, feature_key)
);
GO

CREATE TABLE catalog.plans (
    id                         UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_plans PRIMARY KEY DEFAULT NEWID(),
    product_id                 UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_plans_product REFERENCES catalog.products(id),
    plan_key                   VARCHAR(40)      NOT NULL,
    name                       NVARCHAR(80)     NOT NULL,
    description                NVARCHAR(500)    NULL,
    status                     VARCHAR(20)      NOT NULL CONSTRAINT DF_plans_status DEFAULT 'draft',
    currency                   CHAR(3)          NOT NULL CONSTRAINT DF_plans_currency DEFAULT 'INR',
    base_price_paise           BIGINT           NOT NULL CONSTRAINT DF_plans_base DEFAULT 0,
    seat_price_paise           BIGINT           NOT NULL,
    min_seats                  INT              NOT NULL CONSTRAINT DF_plans_min DEFAULT 1,
    max_seats                  INT              NULL,
    included_credits_per_seat  BIGINT           NOT NULL CONSTRAINT DF_plans_credits DEFAULT 0,
    allow_self_managed         BIT              NOT NULL CONSTRAINT DF_plans_self DEFAULT 1,
    allow_owner_managed        BIT              NOT NULL CONSTRAINT DF_plans_owner DEFAULT 1,
    is_featured                BIT              NOT NULL CONSTRAINT DF_plans_featured DEFAULT 0,
    sort_order                 INT              NOT NULL CONSTRAINT DF_plans_sort DEFAULT 100,
    created_at                 DATETIME2(3)     NOT NULL CONSTRAINT DF_plans_created DEFAULT SYSUTCDATETIME(),
    updated_at                 DATETIME2(3)     NOT NULL CONSTRAINT DF_plans_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_plans_key UNIQUE (product_id, plan_key),
    CONSTRAINT CK_plans_status CHECK (status IN ('draft', 'active', 'retired')),
    CONSTRAINT CK_plans_prices CHECK (base_price_paise >= 0 AND seat_price_paise >= 0 AND included_credits_per_seat >= 0),
    CONSTRAINT CK_plans_seats CHECK (min_seats >= 1 AND (max_seats IS NULL OR max_seats >= min_seats)),
    CONSTRAINT CK_plans_modes CHECK (allow_self_managed = 1 OR allow_owner_managed = 1)
);
GO

CREATE TABLE catalog.plan_features (
    plan_id      UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_plan_features_plan REFERENCES catalog.plans(id) ON DELETE CASCADE,
    feature_key  VARCHAR(60)      NOT NULL CONSTRAINT FK_plan_features_feature REFERENCES catalog.features(feature_key),
    CONSTRAINT PK_plan_features PRIMARY KEY (plan_id, feature_key)
);
GO

-- Volume pricing: from min_seats upward each seat costs seat_price_paise.
CREATE TABLE catalog.plan_seat_tiers (
    plan_id           UNIQUEIDENTIFIER NOT NULL CONSTRAINT FK_plan_tiers_plan REFERENCES catalog.plans(id) ON DELETE CASCADE,
    min_seats         INT              NOT NULL,
    seat_price_paise  BIGINT           NOT NULL,
    CONSTRAINT PK_plan_seat_tiers PRIMARY KEY (plan_id, min_seats),
    CONSTRAINT CK_plan_tiers CHECK (min_seats >= 1 AND seat_price_paise >= 0)
);
GO

-- One-off credit top-ups a company can buy (self-managed billing).
CREATE TABLE catalog.credit_packs (
    id           UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_credit_packs PRIMARY KEY DEFAULT NEWID(),
    pack_key     VARCHAR(40)      NOT NULL,
    name         NVARCHAR(80)     NOT NULL,
    credits      BIGINT           NOT NULL,
    price_paise  BIGINT           NOT NULL,
    currency     CHAR(3)          NOT NULL CONSTRAINT DF_packs_currency DEFAULT 'INR',
    status       VARCHAR(20)      NOT NULL CONSTRAINT DF_packs_status DEFAULT 'active',
    created_at   DATETIME2(3)     NOT NULL CONSTRAINT DF_packs_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_credit_packs_key UNIQUE (pack_key),
    CONSTRAINT CK_credit_packs CHECK (credits > 0 AND price_paise >= 0 AND status IN ('active', 'retired'))
);
GO
