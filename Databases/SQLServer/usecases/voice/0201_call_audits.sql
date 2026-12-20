-- FinKosh Voice Usecase: Call Audit QA, PD Discussion analysis, diarized transcript phrases & compliance flags.
-- All tables use the fVoice_* prefix and support multi-tenant organization isolation.

IF OBJECT_ID(N'dbo.fVoice_call_audits', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_call_audits (
        id                  NVARCHAR(64)     NOT NULL CONSTRAINT PK_fVoice_call_audits PRIMARY KEY,
        organization_id     UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fVoice_ca_org REFERENCES tenancy.organizations(id),
        scope_key           NVARCHAR(128)    NOT NULL,
        uploaded_by         NVARCHAR(128)    NOT NULL,
        filename            NVARCHAR(400)    NOT NULL,
        input_kind          NVARCHAR(16)     NOT NULL CONSTRAINT DF_fVoice_ca_kind DEFAULT N'audio',
        call_type           NVARCHAR(32)     NOT NULL CONSTRAINT DF_fVoice_ca_type DEFAULT N'collection',
        status              NVARCHAR(16)     NOT NULL CONSTRAINT DF_fVoice_ca_status DEFAULT N'queued',
        stage               NVARCHAR(200)    NOT NULL CONSTRAINT DF_fVoice_ca_stage DEFAULT N'',
        error_message       NVARCHAR(1000)   NULL,
        engine              NVARCHAR(64)     NOT NULL CONSTRAINT DF_fVoice_ca_eng DEFAULT N'',
        language            NVARCHAR(16)     NOT NULL CONSTRAINT DF_fVoice_ca_lang DEFAULT N'',
        duration_ms         INT              NOT NULL CONSTRAINT DF_fVoice_ca_dur DEFAULT 0,
        rag_status          NVARCHAR(8)      NULL,
        payment_probability INT              NULL,
        customer_name       NVARCHAR(200)    NULL,
        agent_name          NVARCHAR(200)    NULL,
        customer_sentiment  NVARCHAR(16)     NULL,
        follow_up_priority  NVARCHAR(8)      NULL,
        escalation_needed   BIT              NOT NULL CONSTRAINT DF_fVoice_ca_esc DEFAULT 0,
        model_used          NVARCHAR(200)    NOT NULL CONSTRAINT DF_fVoice_ca_model DEFAULT N'',
        analysis_json       NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fVoice_ca_json DEFAULT N'{}',
        created_at          FLOAT            NOT NULL,
        updated_at          FLOAT            NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fVoice_call_audits_scope' AND object_id = OBJECT_ID(N'dbo.fVoice_call_audits'))
    CREATE INDEX IX_fVoice_call_audits_scope ON dbo.fVoice_call_audits(scope_key, created_at);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fVoice_call_audits_org' AND object_id = OBJECT_ID(N'dbo.fVoice_call_audits'))
    CREATE INDEX IX_fVoice_call_audits_org ON dbo.fVoice_call_audits(organization_id, call_type, created_at DESC);
GO

IF OBJECT_ID(N'dbo.fVoice_call_transcript_phrases', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_call_transcript_phrases (
        id           BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fVoice_call_transcript_phrases PRIMARY KEY,
        call_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fVoice_ctp_call REFERENCES dbo.fVoice_call_audits(id) ON DELETE CASCADE,
        phrase_index INT           NOT NULL,
        speaker      INT           NOT NULL CONSTRAINT DF_fVoice_ctp_spk DEFAULT 0,
        speaker_role NVARCHAR(64)  NULL,
        offset_ms    INT           NOT NULL CONSTRAINT DF_fVoice_ctp_off DEFAULT 0,
        duration_ms  INT           NOT NULL CONSTRAINT DF_fVoice_ctp_dur DEFAULT 0,
        confidence   FLOAT         NULL,
        text         NVARCHAR(MAX) NOT NULL,
        CONSTRAINT UQ_fVoice_phrases_call_seq UNIQUE (call_id, phrase_index)
    );
END;
GO

IF OBJECT_ID(N'dbo.fVoice_call_compliance_flags', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_call_compliance_flags (
        id          BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fVoice_call_compliance_flags PRIMARY KEY,
        call_id     NVARCHAR(64)  NOT NULL CONSTRAINT FK_fVoice_ccf_call REFERENCES dbo.fVoice_call_audits(id) ON DELETE CASCADE,
        flag_code   NVARCHAR(64)  NOT NULL,
        category    NVARCHAR(64)  NOT NULL,
        severity    NVARCHAR(16)  NOT NULL CONSTRAINT DF_fVoice_ccf_sev DEFAULT N'medium',
        description NVARCHAR(MAX) NOT NULL,
        offset_ms   INT           NULL,
        is_resolved BIT           NOT NULL CONSTRAINT DF_fVoice_ccf_res DEFAULT 0,
        created_at  FLOAT         NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fVoice_compliance_call' AND object_id = OBJECT_ID(N'dbo.fVoice_call_compliance_flags'))
    CREATE INDEX IX_fVoice_compliance_call ON dbo.fVoice_call_compliance_flags(call_id, severity);
GO
