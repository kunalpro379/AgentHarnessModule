-- CreditGPT Admin DMS Documents table in FinKosh
IF OBJECT_ID('dbo.fCreditGPT_dms_documents', 'U') IS NULL
CREATE TABLE dbo.fCreditGPT_dms_documents (
    id                      NVARCHAR(80)   NOT NULL PRIMARY KEY,
    application_id          NVARCHAR(64)   NULL,
    case_id                 NVARCHAR(64)   NULL,
    doc_key                 NVARCHAR(160)  NULL,
    title                   NVARCHAR(300)  NOT NULL,
    doc_type                NVARCHAR(80)   NOT NULL DEFAULT 'credit_document',
    file_name               NVARCHAR(260)  NULL,
    mime_type               NVARCHAR(120)  NULL,
    file_size_bytes         BIGINT         NOT NULL DEFAULT 0,
    storage_path            NVARCHAR(600)  NULL,
    approval_status         NVARCHAR(40)   NOT NULL DEFAULT 'pending',
    extracted_markdown      NVARCHAR(MAX)  NULL,
    extracted_tables_json   NVARCHAR(MAX)  NULL,
    metadata_json           NVARCHAR(MAX)  NULL,
    review_notes            NVARCHAR(MAX)  NULL,
    uploaded_by             NVARCHAR(120)  NULL,
    reviewed_by             NVARCHAR(120)  NULL,
    created_at              DATETIME2(3)   NOT NULL DEFAULT SYSUTCDATETIME(),
    updated_at              DATETIME2(3)   NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_fCreditGPT_dms_app_status' AND object_id = OBJECT_ID('dbo.fCreditGPT_dms_documents'))
CREATE INDEX IX_fCreditGPT_dms_app_status ON dbo.fCreditGPT_dms_documents (application_id, approval_status);
GO
