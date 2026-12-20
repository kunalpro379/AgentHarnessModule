-- FinKosh Finance Usecase: Audit trail, RAG feedback, HITL approvals, capability gaps, ingestion jobs & datasets.

IF OBJECT_ID(N'dbo.fFinance_audit_events', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_audit_events (
        id              BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fFinance_audit_events PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_audit_org REFERENCES tenancy.organizations(id),
        ts              FLOAT            NOT NULL,
        partner_id      NVARCHAR(64)     NULL,
        conversation_id NVARCHAR(64)     NULL,
        correlation_id  NVARCHAR(64)     NOT NULL,
        actor           NVARCHAR(64)     NOT NULL,
        action          NVARCHAR(64)     NOT NULL,
        decision        NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_audit_dec DEFAULT N'n/a'
                            CONSTRAINT CK_fFinance_audit_dec CHECK (decision IN (N'allow', N'deny', N'n/a')),
        model_version   NVARCHAR(128)    NULL,
        prompt_version  NVARCHAR(64)     NULL,
        latency_ms      INT              NULL,
        detail_json     NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fFinance_audit_detail DEFAULT N'{}'
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_audit_partner_ts' AND object_id = OBJECT_ID(N'dbo.fFinance_audit_events'))
    CREATE INDEX IX_fFinance_audit_partner_ts ON dbo.fFinance_audit_events(partner_id, ts DESC);
GO

IF OBJECT_ID(N'dbo.fFinance_rag_feedback', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_rag_feedback (
        id              BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fFinance_rag_feedback PRIMARY KEY,
        partner_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_ragfb_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        conversation_id NVARCHAR(64)  NOT NULL,
        message_id      NVARCHAR(64)  NOT NULL,
        rating          INT           NOT NULL CONSTRAINT CK_fFinance_ragfb_rating CHECK (rating BETWEEN -1 AND 1),
        note            NVARCHAR(500) NOT NULL CONSTRAINT DF_fFinance_ragfb_note DEFAULT N'',
        created_at      FLOAT         NOT NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_approvals', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_approvals (
        id              NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_approvals PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_app_org REFERENCES tenancy.organizations(id),
        partner_id      NVARCHAR(64)     NOT NULL CONSTRAINT FK_fFinance_app_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        action_type     NVARCHAR(64)     NOT NULL,
        payload_json    NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fFinance_app_payload DEFAULT N'{}',
        status          NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_app_status DEFAULT N'pending'
                            CONSTRAINT CK_fFinance_app_status CHECK (status IN (N'pending', N'approved', N'rejected')),
        reviewer        NVARCHAR(64)     NULL,
        created_at      FLOAT            NOT NULL,
        reviewed_at     FLOAT            NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_capability_gaps', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_capability_gaps (
        id              NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_capability_gaps PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_cg_org REFERENCES tenancy.organizations(id),
        partner_id      NVARCHAR(64)     NULL     CONSTRAINT FK_fFinance_cg_partner REFERENCES dbo.fFinance_partners(id),
        correlation_id  NVARCHAR(64)     NOT NULL,
        user_query      NVARCHAR(MAX)    NOT NULL,
        gap_category    NVARCHAR(64)     NOT NULL,
        status          NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_cg_status DEFAULT N'logged',
        created_at      FLOAT            NOT NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_ingestion_jobs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_ingestion_jobs (
        id               NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_ingestion_jobs PRIMARY KEY,
        organization_id  UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_ij_org REFERENCES tenancy.organizations(id),
        doc_key          NVARCHAR(128)    NOT NULL,
        title            NVARCHAR(300)    NOT NULL,
        filename         NVARCHAR(260)    NOT NULL,
        doc_type         NVARCHAR(32)     NOT NULL,
        source_authority NVARCHAR(64)     NOT NULL,
        status           NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_ij_status DEFAULT N'pending'
                             CONSTRAINT CK_fFinance_ij_status CHECK (status IN (N'pending', N'processing', N'approved', N'failed')),
        progress_pct     INT              NOT NULL CONSTRAINT DF_fFinance_ij_pct DEFAULT 0,
        stage            NVARCHAR(120)    NOT NULL CONSTRAINT DF_fFinance_ij_stage DEFAULT N'Queued',
        chunks_created   INT              NOT NULL CONSTRAINT DF_fFinance_ij_chunks DEFAULT 0,
        uploaded_by      NVARCHAR(200)    NOT NULL,
        error_message    NVARCHAR(MAX)    NULL,
        document_id      NVARCHAR(64)     NULL,
        created_at       FLOAT            NOT NULL,
        completed_at     FLOAT            NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_ingestion_job_events', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_ingestion_job_events (
        id           NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_ingestion_job_events PRIMARY KEY,
        job_id       NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_ije_job REFERENCES dbo.fFinance_ingestion_jobs(id) ON DELETE CASCADE,
        stage        NVARCHAR(120) NOT NULL,
        progress_pct INT           NOT NULL,
        created_at   FLOAT         NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_ingestion_job_events_job_created' AND object_id = OBJECT_ID(N'dbo.fFinance_ingestion_job_events'))
    CREATE INDEX IX_fFinance_ingestion_job_events_job_created ON dbo.fFinance_ingestion_job_events(job_id, created_at);
GO

IF OBJECT_ID(N'dbo.fFinance_partner_datasets', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_datasets (
        id              NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_partner_datasets PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_ds_org REFERENCES tenancy.organizations(id),
        partner_id      NVARCHAR(64)     NOT NULL CONSTRAINT FK_fFinance_ds_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        dataset_name    NVARCHAR(128)    NOT NULL,
        table_slug      NVARCHAR(128)    NOT NULL,
        filename        NVARCHAR(260)    NOT NULL,
        columns_json    NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fFinance_ds_cols DEFAULT N'[]',
        rows_json       NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fFinance_ds_rows DEFAULT N'[]',
        row_count       INT              NOT NULL CONSTRAINT DF_fFinance_ds_cnt DEFAULT 0,
        summary_text    NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fFinance_ds_sum DEFAULT N'',
        document_id     NVARCHAR(64)     NULL,
        created_at      FLOAT            NOT NULL
    );
END;
GO
