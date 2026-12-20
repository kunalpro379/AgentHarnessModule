-- FinKosh Voice Usecase: Interactive STT/TTS voice sessions & real-time collection/advisory turns.

IF OBJECT_ID(N'dbo.fVoice_voice_sessions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_voice_sessions (
        id              NVARCHAR(64)     NOT NULL CONSTRAINT PK_fVoice_voice_sessions PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fVoice_vs_org REFERENCES tenancy.organizations(id),
        partner_id      NVARCHAR(64)     NULL,
        user_id         UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fVoice_vs_user REFERENCES iam.users(id),
        conversation_id NVARCHAR(64)     NULL,
        session_type    NVARCHAR(64)     NOT NULL CONSTRAINT DF_fVoice_vs_type DEFAULT N'assistant_voice',
        case_id         NVARCHAR(100)    NULL,
        language_code   NVARCHAR(16)     NOT NULL CONSTRAINT DF_fVoice_vs_lang DEFAULT N'en-IN',
        status          NVARCHAR(32)     NOT NULL CONSTRAINT DF_fVoice_vs_status DEFAULT N'active',
        final_sentiment NVARCHAR(32)     NULL,
        next_action     NVARCHAR(128)    NULL,
        metadata_json   NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fVoice_vs_meta DEFAULT N'{}',
        started_at      FLOAT            NOT NULL,
        ended_at        FLOAT            NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fVoice_sessions_org' AND object_id = OBJECT_ID(N'dbo.fVoice_voice_sessions'))
    CREATE INDEX IX_fVoice_sessions_org ON dbo.fVoice_voice_sessions(organization_id, started_at DESC);
GO

IF OBJECT_ID(N'dbo.fVoice_voice_turns', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fVoice_voice_turns (
        id                BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fVoice_voice_turns PRIMARY KEY,
        session_id        NVARCHAR(64)  NOT NULL CONSTRAINT FK_fVoice_vt_session REFERENCES dbo.fVoice_voice_sessions(id) ON DELETE CASCADE,
        turn_index        INT           NOT NULL,
        speaker           NVARCHAR(32)  NOT NULL,
        transcript        NVARCHAR(MAX) NOT NULL,
        audio_duration_ms INT           NOT NULL CONSTRAINT DF_fVoice_vt_dur DEFAULT 0,
        stt_confidence    FLOAT         NULL,
        sentiment_label   NVARCHAR(32)  NULL,
        tts_voice         NVARCHAR(64)  NULL,
        created_at        FLOAT         NOT NULL,
        CONSTRAINT UQ_fVoice_turns_session_seq UNIQUE (session_id, turn_index)
    );
END;
GO
