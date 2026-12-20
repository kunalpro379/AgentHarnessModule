-- FinKosh CreditGPT Usecase: Quick Credit Enquiry inputs & consolidated CRS underwriting/scoring tables.
-- Replaces redundant empty + *_crs pairs with strongly-typed, deduplicated fCreditGPT_* tables.

IF OBJECT_ID(N'dbo.fCreditGPT_enquiry_demographics', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_enquiry_demographics (
        id                 BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_enquiry_demographics PRIMARY KEY,
        organization_id    UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_ed_org REFERENCES tenancy.organizations(id),
        application_id     NVARCHAR(100)    NOT NULL,
        applicant_type     NVARCHAR(100)    NOT NULL CONSTRAINT DF_fCreditGPT_ed_type DEFAULT N'Applicant',
        rapid_name         NVARCHAR(400)    NULL,
        rapid_address      NVARCHAR(1000)   NULL,
        pan_aadhar_linking NVARCHAR(50)     NULL,
        created_at         DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_ed_created DEFAULT SYSUTCDATETIME(),
        CONSTRAINT UQ_fCreditGPT_enq_demo UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_enquiry_banking', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_enquiry_banking (
        id                   BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_enquiry_banking PRIMARY KEY,
        organization_id      UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_eb_org REFERENCES tenancy.organizations(id),
        application_id       NVARCHAR(100)    NOT NULL,
        applicant_type       NVARCHAR(100)    NOT NULL CONSTRAINT DF_fCreditGPT_eb_type DEFAULT N'Applicant',
        total_emi            DECIMAL(15,2)    NULL,
        net_monthly_income   DECIMAL(15,2)    NULL,
        bounce_flag          BIT              NULL,
        customer_type        NVARCHAR(100)    NULL,
        salary_credit_months INT              NULL,
        rapid_bank_name      NVARCHAR(200)    NULL,
        stmt_bank_name       NVARCHAR(200)    NULL,
        rapid_account_number NVARCHAR(60)     NULL,
        stmt_account_number  NVARCHAR(60)     NULL,
        pan_aadhar_linking   NVARCHAR(50)     NULL,
        created_at           DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_eb_created DEFAULT SYSUTCDATETIME(),
        CONSTRAINT UQ_fCreditGPT_enq_bank UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_enquiry_bureau', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_enquiry_bureau (
        id              BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_enquiry_bureau PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_ebur_org REFERENCES tenancy.organizations(id),
        application_id  NVARCHAR(100)    NOT NULL,
        applicant_type  NVARCHAR(100)    NOT NULL CONSTRAINT DF_fCreditGPT_ebur_type DEFAULT N'Applicant',
        cibil_score     INT              NULL,
        derog_status    NVARCHAR(100)    NULL,
        loan_exposure   DECIMAL(15,2)    NULL,
        loan_type       NVARCHAR(100)    NULL,
        dpd_6m          INT              NULL,
        created_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_ebur_created DEFAULT SYSUTCDATETIME(),
        CONSTRAINT UQ_fCreditGPT_enq_bureau UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_applications', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_applications (
        id                     BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_applications PRIMARY KEY,
        organization_id        UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_crsapp_org REFERENCES tenancy.organizations(id),
        application_id         NVARCHAR(100)    NOT NULL,
        applicant_type         NVARCHAR(100)    NOT NULL CONSTRAINT DF_fCreditGPT_crsapp_type DEFAULT N'APPLICANT',
        customer_name          NVARCHAR(300)    NULL,
        dob                    DATE             NULL,
        product                NVARCHAR(200)    NULL,
        requested_loan_amount  DECIMAL(15,2)    NULL,
        branch                 NVARCHAR(200)    NULL,
        state                  NVARCHAR(100)    NULL,
        application_status     NVARCHAR(100)    NULL,
        stage                  NVARCHAR(100)    NULL,
        loan_scheme            NVARCHAR(100)    NULL,
        roi                    DECIMAL(6,2)     NULL,
        tenure_months          INT              NULL,
        final_score            DECIMAL(8,2)     NULL,
        percentage             DECIMAL(6,2)     NULL,
        processing_stage       NVARCHAR(200)    NULL,
        processing_sub_stage   NVARCHAR(200)    NULL,
        processing_status      NVARCHAR(100)    NULL,
        bot_status             NVARCHAR(100)    NULL,
        remarks                NVARCHAR(MAX)    NULL,
        failure_reason         NVARCHAR(MAX)    NULL,
        bot_id                 NVARCHAR(100)    NULL,
        retry_count            INT              NOT NULL CONSTRAINT DF_fCreditGPT_crsapp_retry DEFAULT 0,
        record_inserted_at     DATETIME2(3)     NULL,
        started_at             DATETIME2(3)     NULL,
        ended_at               DATETIME2(3)     NULL,
        CONSTRAINT UQ_fCreditGPT_crs_apps UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_demographics', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_demographics (
        id                   BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_demographics PRIMARY KEY,
        application_id       NVARCHAR(100) NOT NULL,
        applicant_type       NVARCHAR(100) NOT NULL,
        name                 NVARCHAR(400) NULL,
        gender               NVARCHAR(32)  NULL,
        date_of_birth        DATE          NULL,
        address              NVARCHAR(MAX) NULL,
        marital_status       NVARCHAR(64)  NULL,
        residential_status   NVARCHAR(200) NULL,
        aadhar_number        NVARCHAR(64)  NULL,
        pan_number           NVARCHAR(32)  NULL,
        pan_verification     NVARCHAR(64)  NULL,
        aadhar_verification  NVARCHAR(64)  NULL,
        pan_aadhar_linking   NVARCHAR(64)  NULL,
        pincode              NVARCHAR(16)  NULL,
        age                  INT           NULL,
        final_score          DECIMAL(8,2)  NULL,
        percentage           DECIMAL(6,2)  NULL,
        address_verification NVARCHAR(MAX) NULL,
        ovd_verification     NVARCHAR(MAX) NULL,
        property_owner       BIT           NULL,
        CONSTRAINT UQ_fCreditGPT_crs_demo UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_banking_income', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_banking_income (
        id                      BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_banking_income PRIMARY KEY,
        application_id          NVARCHAR(100) NOT NULL,
        applicant_type          NVARCHAR(100) NOT NULL,
        pan_number              NVARCHAR(32)  NULL,
        education_qualification NVARCHAR(200) NULL,
        customer_category       NVARCHAR(200) NULL,
        customer_designation    NVARCHAR(200) NULL,
        company_type            NVARCHAR(200) NULL,
        nature_of_business      NVARCHAR(200) NULL,
        industry                NVARCHAR(200) NULL,
        sub_industry            NVARCHAR(200) NULL,
        office_address          NVARCHAR(510) NULL,
        monthly_income          DECIMAL(15,2) NULL,
        account_type            NVARCHAR(100) NULL,
        bank_name               NVARCHAR(510) NULL,
        average_bank_balance    DECIMAL(15,2) NULL,
        bank_stability_months   INT           NULL,
        banking_turnover        DECIMAL(15,2) NULL,
        salary_details          NVARCHAR(200) NULL,
        emi_vs_total_income_pct DECIMAL(8,2)  NULL,
        income_considered       BIT           NULL,
        no_of_bank_accounts     INT           NULL,
        banking_considered      NVARCHAR(100) NULL,
        account_number          NVARCHAR(100) NULL,
        CONSTRAINT UQ_fCreditGPT_crs_banking UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_bureau_summary', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_bureau_summary (
        id                        BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_bureau_summary PRIMARY KEY,
        application_id            NVARCHAR(100) NOT NULL,
        applicant_type            NVARCHAR(100) NOT NULL,
        pan_number                NVARCHAR(32)  NULL,
        cibil_crif_score          INT           NULL,
        total_active_accounts     INT           NULL,
        overdue_accounts          INT           NULL,
        balance_current           DECIMAL(15,2) NULL,
        balance_overdue           DECIMAL(15,2) NULL,
        enquiries_last_12m        INT           NULL,
        dpd_30_plus_count         INT           NULL,
        dpd_90_plus_count         INT           NULL,
        written_off_settled_count INT           NULL,
        property_loan_count       INT           NULL,
        CONSTRAINT UQ_fCreditGPT_crs_bureau UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_collateral', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_collateral (
        id                 BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_collateral PRIMARY KEY,
        application_id     NVARCHAR(100) NOT NULL,
        applicant_type     NVARCHAR(100) NOT NULL,
        pan_number         NVARCHAR(32)  NULL,
        collateral_type    NVARCHAR(100) NULL,
        occupancy_status   NVARCHAR(200) NULL,
        collateral_address NVARCHAR(MAX) NULL,
        collateral_value   DECIMAL(15,2) NULL,
        CONSTRAINT UQ_fCreditGPT_crs_collateral UNIQUE (application_id, applicant_type)
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_field_scores', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_field_scores (
        id             BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_field_scores PRIMARY KEY,
        application_id NVARCHAR(100) NOT NULL,
        applicant_type NVARCHAR(100) NOT NULL,
        pan_number     NVARCHAR(32)  NULL,
        section        NVARCHAR(150) NOT NULL,
        field_name     NVARCHAR(150) NOT NULL,
        field_value    NVARCHAR(500) NULL,
        assigned_score DECIMAL(10,2) NULL,
        actual_score   DECIMAL(10,2) NULL,
        scored_at      DATETIME2(3)  NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_crs_field_scores_app' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_crs_field_scores'))
    CREATE INDEX IX_fCreditGPT_crs_field_scores_app ON dbo.fCreditGPT_crs_field_scores(application_id, applicant_type, section);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_crs_segment_scores', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_crs_segment_scores (
        id             BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_crs_segment_scores PRIMARY KEY,
        application_id NVARCHAR(100) NOT NULL,
        applicant_type NVARCHAR(100) NOT NULL,
        pan_number     NVARCHAR(32)  NULL,
        section        NVARCHAR(150) NOT NULL,
        segment_weight DECIMAL(10,2) NULL,
        weighted_score DECIMAL(10,2) NULL,
        scored_at      DATETIME2(3)  NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_crs_seg_scores_app' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_crs_segment_scores'))
    CREATE INDEX IX_fCreditGPT_crs_seg_scores_app ON dbo.fCreditGPT_crs_segment_scores(application_id, applicant_type, section);
GO
