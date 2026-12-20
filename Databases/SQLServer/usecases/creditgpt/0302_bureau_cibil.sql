-- FinKosh CreditGPT Usecase: Normalized CIBIL bureau report tables with strict referential integrity.

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_personal_info', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_personal_info (
        report_id         NVARCHAR(64)     NOT NULL CONSTRAINT PK_fCreditGPT_cibil_personal_info PRIMARY KEY,
        organization_id   UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_cpi_org REFERENCES tenancy.organizations(id),
        case_id           NVARCHAR(100)    NULL,
        name              NVARCHAR(400)    NOT NULL,
        date_of_birth     DATE             NULL,
        gender            CHAR(1)          NULL,
        pan               NVARCHAR(16)     NULL,
        passport_number   NVARCHAR(32)     NULL,
        voter_id          NVARCHAR(32)     NULL,
        driving_license   NVARCHAR(32)     NULL,
        aadhaar_number    NVARCHAR(20)     NULL,
        report_date       DATE             NOT NULL CONSTRAINT DF_fCreditGPT_cpi_rdate DEFAULT CAST(GETDATE() AS DATE),
        extraction_status NVARCHAR(40)     NULL,
        source            NVARCHAR(100)    NULL,
        created_at        DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_cpi_created DEFAULT SYSUTCDATETIME(),
        updated_at        DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_cpi_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_personal_case' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_personal_info'))
    CREATE INDEX IX_fCreditGPT_cibil_personal_case ON dbo.fCreditGPT_cibil_personal_info(case_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_fCreditGPT_cibil_personal_pan' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_personal_info'))
    CREATE UNIQUE INDEX UQ_fCreditGPT_cibil_personal_pan ON dbo.fCreditGPT_cibil_personal_info(pan, report_date) WHERE pan IS NOT NULL;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_scores', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_scores (
        score_id    INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cibil_scores PRIMARY KEY,
        report_id   NVARCHAR(64)  NOT NULL CONSTRAINT FK_fCreditGPT_cs_report REFERENCES dbo.fCreditGPT_cibil_personal_info(report_id) ON DELETE CASCADE,
        case_id     NVARCHAR(100) NULL,
        score       INT           NULL,
        score_date  DATE          NOT NULL,
        score_type  NVARCHAR(50)  NULL,
        source      NVARCHAR(100) NULL,
        created_at  DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_cs_created DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_scores_report' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_scores'))
    CREATE INDEX IX_fCreditGPT_cibil_scores_report ON dbo.fCreditGPT_cibil_scores(report_id, score_date DESC);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_contact_info', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_contact_info (
        contact_id       INT            IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cibil_contact_info PRIMARY KEY,
        report_id        NVARCHAR(64)   NOT NULL CONSTRAINT FK_fCreditGPT_cci_report REFERENCES dbo.fCreditGPT_cibil_personal_info(report_id) ON DELETE CASCADE,
        case_id          NVARCHAR(100)  NULL,
        address_type     NVARCHAR(32)   NULL,
        address          NVARCHAR(1000) NULL,
        telephone_number NVARCHAR(20)   NULL,
        mobile_number    NVARCHAR(20)   NULL,
        email_address    NVARCHAR(150)  NULL,
        source           NVARCHAR(100)  NULL,
        created_at       DATETIME2(3)   NOT NULL CONSTRAINT DF_fCreditGPT_cci_created DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_contact_report' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_contact_info'))
    CREATE INDEX IX_fCreditGPT_cibil_contact_report ON dbo.fCreditGPT_cibil_contact_info(report_id);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_employment_info', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_employment_info (
        employment_id   INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cibil_employment_info PRIMARY KEY,
        report_id       NVARCHAR(64)  NOT NULL CONSTRAINT FK_fCreditGPT_cei_report REFERENCES dbo.fCreditGPT_cibil_personal_info(report_id) ON DELETE CASCADE,
        case_id         NVARCHAR(100) NULL,
        occupation_type NVARCHAR(100) NULL,
        monthly_income  DECIMAL(15,2) NULL,
        annual_income   DECIMAL(15,2) NULL,
        source          NVARCHAR(100) NULL,
        created_at      DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_cei_created DEFAULT SYSUTCDATETIME(),
        updated_at      DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_cei_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_emp_report' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_employment_info'))
    CREATE INDEX IX_fCreditGPT_cibil_emp_report ON dbo.fCreditGPT_cibil_employment_info(report_id);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_accounts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_accounts (
        account_info_id      INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cibil_accounts PRIMARY KEY,
        report_id            NVARCHAR(64)  NOT NULL CONSTRAINT FK_fCreditGPT_ca_report REFERENCES dbo.fCreditGPT_cibil_personal_info(report_id) ON DELETE CASCADE,
        case_id              NVARCHAR(100) NULL,
        lender_name          NVARCHAR(400) NULL,
        account_number       NVARCHAR(64)  NOT NULL,
        account_type         NVARCHAR(100) NULL,
        ownership_type       NVARCHAR(40)  NULL,
        date_opened          DATE          NULL,
        date_of_last_payment DATE          NULL,
        date_closed          DATE          NULL,
        loan_amount          DECIMAL(15,2) NULL,
        current_balance      DECIMAL(15,2) NULL,
        amount_overdue       DECIMAL(15,2) NULL,
        sanctioned_amount    DECIMAL(15,2) NULL,
        cash_limit           DECIMAL(15,2) NULL,
        written_off_amount   DECIMAL(15,2) NULL,
        account_status       NVARCHAR(32)  NULL,
        derog_status         NVARCHAR(40)  NULL,
        source               NVARCHAR(100) NULL,
        created_at           DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_ca_created DEFAULT SYSUTCDATETIME(),
        updated_at           DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_ca_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_acct_report' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_accounts'))
    CREATE INDEX IX_fCreditGPT_cibil_acct_report ON dbo.fCreditGPT_cibil_accounts(report_id, account_type, account_status);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_enquiries', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_enquiries (
        enquiry_id      INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cibil_enquiries PRIMARY KEY,
        report_id       NVARCHAR(64)  NOT NULL CONSTRAINT FK_fCreditGPT_cenq_report REFERENCES dbo.fCreditGPT_cibil_personal_info(report_id) ON DELETE CASCADE,
        case_id         NVARCHAR(100) NULL,
        enquiry_date    DATE          NOT NULL,
        lender_name     NVARCHAR(400) NULL,
        enquiry_purpose NVARCHAR(100) NULL,
        enquiry_amount  DECIMAL(15,2) NULL,
        source          NVARCHAR(100) NULL,
        created_at      DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_cenq_created DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_enq_report' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_enquiries'))
    CREATE INDEX IX_fCreditGPT_cibil_enq_report ON dbo.fCreditGPT_cibil_enquiries(report_id, enquiry_date DESC);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_cibil_payment_history', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cibil_payment_history (
        payment_history_id INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cibil_payment_history PRIMARY KEY,
        account_info_id    INT           NOT NULL CONSTRAINT FK_fCreditGPT_cph_acct REFERENCES dbo.fCreditGPT_cibil_accounts(account_info_id) ON DELETE CASCADE,
        case_id            NVARCHAR(100) NULL,
        month_year         DATE          NOT NULL,
        dpd                INT           NOT NULL CONSTRAINT DF_fCreditGPT_cph_dpd DEFAULT 0,
        payment_status     NVARCHAR(20)  NULL,
        source             NVARCHAR(100) NULL,
        created_at         DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_cph_created DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cibil_ph_acct' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cibil_payment_history'))
    CREATE INDEX IX_fCreditGPT_cibil_ph_acct ON dbo.fCreditGPT_cibil_payment_history(account_info_id, month_year DESC);
GO
