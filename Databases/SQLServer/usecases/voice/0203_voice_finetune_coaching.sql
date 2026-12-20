-- FinKosh Voice & CallAudit Usecase: Supervisor reviews, real-time coaching telemetry & base-model fine-tuning jobs.

IF OBJECT_ID(N'dbo.fVoice_call_supervisor_reviews', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_call_supervisor_reviews (
        id                    NVARCHAR(64)  NOT NULL CONSTRAINT PK_fVoice_call_reviews PRIMARY KEY,
        call_id               NVARCHAR(64)  NOT NULL CONSTRAINT FK_fVoice_rev_call REFERENCES dbo.fVoice_call_audits(id) ON DELETE CASCADE,
        reviewer              NVARCHAR(128) NOT NULL,
        override_rag          NVARCHAR(8)   NULL,
        supervisor_notes      NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fVoice_rev_notes DEFAULT N'',
        approved_for_finetune BIT           NOT NULL CONSTRAINT DF_fVoice_rev_ft DEFAULT 0,
        created_at            FLOAT         NOT NULL,
        updated_at            FLOAT         NOT NULL,
        CONSTRAINT UQ_fVoice_rev_call UNIQUE (call_id)
    );
END;
GO

IF OBJECT_ID(N'dbo.fVoice_call_live_coaching', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_call_live_coaching (
        id                  NVARCHAR(64)  NOT NULL CONSTRAINT PK_fVoice_live_coach PRIMARY KEY,
        session_id          NVARCHAR(64)  NULL,
        call_id             NVARCHAR(64)  NULL,
        call_type           NVARCHAR(32)  NOT NULL CONSTRAINT DF_fVoice_lc_type DEFAULT N'collection',
        utterance           NVARCHAR(MAX) NOT NULL,
        sentiment           NVARCHAR(32)  NOT NULL,
        urgency             NVARCHAR(16)  NOT NULL,
        next_best_response  NVARCHAR(MAX) NOT NULL,
        flags_json          NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fVoice_lc_flags DEFAULT N'[]',
        created_at          FLOAT         NOT NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fVoice_model_finetune_jobs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_model_finetune_jobs (
        id               NVARCHAR(64)  NOT NULL CONSTRAINT PK_fVoice_ft_jobs PRIMARY KEY,
        base_model       NVARCHAR(160) NOT NULL,
        provider         NVARCHAR(64)  NOT NULL,
        dataset_path     NVARCHAR(500) NOT NULL,
        example_count    INT           NOT NULL CONSTRAINT DF_fVoice_ft_cnt DEFAULT 0,
        status           NVARCHAR(32)  NOT NULL,
        fine_tuned_model NVARCHAR(200) NULL,
        external_job_id  NVARCHAR(128) NULL,
        metrics_json     NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fVoice_ft_metrics DEFAULT N'{}',
        created_at       FLOAT         NOT NULL,
        updated_at       FLOAT         NOT NULL
    );
END;
GO
