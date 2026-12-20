-- FinKosh CreditGPT Usecase: Master configuration, rules, product lookup & CRS scoring masters.
-- Consolidates duplicate empty/CRS master tables and eliminates bracketed/hyphenated/typo column names.

IF OBJECT_ID(N'dbo.fCreditGPT_workflows', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_workflows (
        id              INT              IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_workflows PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_wf_org REFERENCES tenancy.organizations(id),
        workflow_name   NVARCHAR(200)    NOT NULL,
        workflow_code   NVARCHAR(100)    NOT NULL CONSTRAINT UQ_fCreditGPT_wf_code UNIQUE,
        description     NVARCHAR(MAX)    NULL,
        is_active       BIT              NOT NULL CONSTRAINT DF_fCreditGPT_wf_active DEFAULT 1,
        created_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_wf_created DEFAULT SYSUTCDATETIME(),
        updated_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_wf_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_product_master', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_product_master (
        id                   INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_product_master PRIMARY KEY,
        product              NVARCHAR(200) NOT NULL CONSTRAINT UQ_fCreditGPT_product_master UNIQUE,
        emi_type             NVARCHAR(50)  NULL,
        scheme_type          NVARCHAR(50)  NULL,
        loan_type            NVARCHAR(50)  NULL,
        loan_classification  NVARCHAR(50)  NULL,
        live_lap_tradelines  NVARCHAR(20)  NULL,
        is_active            BIT           NOT NULL CONSTRAINT DF_fCreditGPT_pm_active DEFAULT 1,
        created_at           DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_pm_created DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_rules', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_rules (
        rule_number       NVARCHAR(50)     NOT NULL CONSTRAINT PK_fCreditGPT_rules PRIMARY KEY,
        organization_id   UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_rules_org REFERENCES tenancy.organizations(id),
        rule_description  NVARCHAR(MAX)    NULL,
        applicant_type    NVARCHAR(100)    NULL,
        match_criteria    NVARCHAR(300)    NULL,
        source_columns    NVARCHAR(1000)   NULL,
        condition_expr    NVARCHAR(MAX)    NULL,
        svnet_expr        NVARCHAR(MAX)    NULL,
        exception_remark  NVARCHAR(500)    NULL,
        workflow_code     NVARCHAR(100)    NULL,
        scripts           NVARCHAR(MAX)    NULL,
        rule_weightage    INT              NULL,
        deviation_level   NVARCHAR(20)     NULL,
        rule_sql_query    NVARCHAR(MAX)    NULL,
        is_active         BIT              NOT NULL CONSTRAINT DF_fCreditGPT_rules_active DEFAULT 1,
        created_at        DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_rules_created DEFAULT SYSUTCDATETIME(),
        updated_at        DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_rules_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_rules_wf' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_rules'))
    CREATE INDEX IX_fCreditGPT_rules_wf ON dbo.fCreditGPT_rules(workflow_code, deviation_level);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_pincode_master', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_pincode_master (
        pincode        NVARCHAR(16)  NOT NULL CONSTRAINT PK_fCreditGPT_pincode_master PRIMARY KEY,
        hfs_score      DECIMAL(10,2) NULL,
        assigned_score DECIMAL(10,2) NULL,
        modified_at    DATETIME2(3)  NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_segment_master', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_segment_master (
        section        NVARCHAR(150) NOT NULL CONSTRAINT PK_fCreditGPT_crs_segment_master PRIMARY KEY,
        segment_weight DECIMAL(10,2) NOT NULL CONSTRAINT DF_fCreditGPT_csm_weight DEFAULT 0,
        status         NVARCHAR(50)  NOT NULL CONSTRAINT DF_fCreditGPT_csm_status DEFAULT N'Active',
        updated_at     DATETIME2(3)  NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_field_master', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_field_master (
        id             INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_field_master PRIMARY KEY,
        section        NVARCHAR(150) NOT NULL,
        field_name     NVARCHAR(150) NOT NULL,
        assigned_score DECIMAL(10,2) NULL,
        status         NVARCHAR(50)  NOT NULL CONSTRAINT DF_fCreditGPT_cfm_status DEFAULT N'Active',
        updated_at     DATETIME2(3)  NULL,
        CONSTRAINT UQ_fCreditGPT_crs_field_master UNIQUE (section, field_name)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_score_master', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_score_master (
        id             INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_score_master PRIMARY KEY,
        product        NVARCHAR(100) NOT NULL,
        sub_product    NVARCHAR(100) NOT NULL,
        segment        NVARCHAR(150) NOT NULL,
        field_name     NVARCHAR(150) NOT NULL,
        field_value    NVARCHAR(300) NOT NULL,
        max_score      DECIMAL(10,2) NULL,
        hfs_score      DECIMAL(10,2) NULL,
        assigned_score DECIMAL(10,2) NULL,
        status         NVARCHAR(50)  NOT NULL CONSTRAINT DF_fCreditGPT_cscm_status DEFAULT N'Active'
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_score_master_lookup' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_crs_score_master'))
    CREATE INDEX IX_fCreditGPT_score_master_lookup ON dbo.fCreditGPT_crs_score_master(product, sub_product, segment, field_name);
GO
