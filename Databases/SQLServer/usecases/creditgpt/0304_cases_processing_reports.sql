-- FinKosh CreditGPT Usecase: Case orchestration, stage logs, user queue, agent step audit, daily flags, reports & chat.

IF OBJECT_ID(N'dbo.fCreditGPT_cases', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_cases (
        id              BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_cases PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_cases_org REFERENCES tenancy.organizations(id),
        case_id         NVARCHAR(100)    NOT NULL,
        agent_type      NVARCHAR(100)    NOT NULL,
        start_stage     NVARCHAR(200)    NOT NULL,
        end_stage       NVARCHAR(200)    NOT NULL,
        status          NVARCHAR(40)     NOT NULL CONSTRAINT DF_fCreditGPT_cases_status DEFAULT N'RUNNING',
        stop_reason     NVARCHAR(1000)   NULL,
        error_message   NVARCHAR(MAX)    NULL,
        started_at      DATETIME2(3)     NOT NULL,
        ended_at        DATETIME2(3)     NULL,
        total_time_ms   INT              NULL,
        created_by      NVARCHAR(200)    NOT NULL CONSTRAINT DF_fCreditGPT_cases_by DEFAULT N'system',
        run_id          NVARCHAR(128)    NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_cases_case' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cases'))
    CREATE INDEX IX_fCreditGPT_cases_case ON dbo.fCreditGPT_cases(case_id, started_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_fCreditGPT_cases_run' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_cases'))
    CREATE UNIQUE INDEX UQ_fCreditGPT_cases_run ON dbo.fCreditGPT_cases(run_id) WHERE run_id IS NOT NULL;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_case_users', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_case_users (
        id          INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_case_users PRIMARY KEY,
        case_id     NVARCHAR(100) NOT NULL,
        user_id     NVARCHAR(200) NOT NULL,
        action      NVARCHAR(100) NOT NULL,
        actioned_at DATETIME2(3)  NOT NULL,
        agent_type  NVARCHAR(100) NULL,
        run_id      NVARCHAR(128) NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_case_users_case' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_case_users'))
    CREATE INDEX IX_fCreditGPT_case_users_case ON dbo.fCreditGPT_case_users(case_id, run_id);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_stage_logs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_stage_logs (
        id            INT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_stage_logs PRIMARY KEY,
        case_id       NVARCHAR(100) NOT NULL,
        stage_name    NVARCHAR(200) NOT NULL,
        status        NVARCHAR(40)  NOT NULL CONSTRAINT DF_fCreditGPT_sl_status DEFAULT N'RUNNING',
        error_message NVARCHAR(MAX) NULL,
        started_at    DATETIME2(3)  NOT NULL,
        ended_at      DATETIME2(3)  NULL,
        duration_ms   INT           NULL,
        agent_type    NVARCHAR(100) NULL,
        run_id        NVARCHAR(128) NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_stage_logs_case' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_stage_logs'))
    CREATE INDEX IX_fCreditGPT_stage_logs_case ON dbo.fCreditGPT_stage_logs(case_id, run_id, started_at);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_user_pool', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_user_pool (
        id              BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_user_pool PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_up_org REFERENCES tenancy.organizations(id),
        user_id         NVARCHAR(80)     NOT NULL,
        application_id  NVARCHAR(80)     NOT NULL,
        status          NVARCHAR(40)     NULL,
        assigned_at     DATETIME2(3)     NULL CONSTRAINT DF_fCreditGPT_up_assigned DEFAULT SYSUTCDATETIME(),
        remarks         NVARCHAR(1000)   NULL,
        completed_at    DATETIME2(3)     NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_user_pool_app' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_user_pool'))
    CREATE INDEX IX_fCreditGPT_user_pool_app ON dbo.fCreditGPT_user_pool(user_id, application_id);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_assessment_processing', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_assessment_processing (
        execution_id       BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_assessment_processing PRIMARY KEY,
        organization_id    UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_ap_org REFERENCES tenancy.organizations(id),
        thread_id          NVARCHAR(200)    NOT NULL,
        application_id     NVARCHAR(100)    NOT NULL CONSTRAINT DF_fCreditGPT_ap_appid DEFAULT N'0',
        applicant_name     NVARCHAR(200)    NOT NULL CONSTRAINT DF_fCreditGPT_ap_name DEFAULT N'',
        stage_name         NVARCHAR(200)    NULL,
        step_name          NVARCHAR(300)    NULL,
        agent_or_tool_name NVARCHAR(100)    NULL,
        step_status        NVARCHAR(50)     NULL,
        input_data         NVARCHAR(MAX)    NULL,
        output_data        NVARCHAR(MAX)    NULL,
        started_at         DATETIME2(3)     NULL,
        completed_at       DATETIME2(3)     NULL,
        duration_ms        BIGINT           NULL,
        error_message      NVARCHAR(MAX)    NULL,
        retry_count        INT              NOT NULL CONSTRAINT DF_fCreditGPT_ap_retry DEFAULT 0
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_assess_proc_thread' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_assessment_processing'))
    CREATE INDEX IX_fCreditGPT_assess_proc_thread ON dbo.fCreditGPT_assessment_processing(application_id, thread_id, started_at);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_control_daily_flags', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_control_daily_flags (
        id              BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_control_daily_flags PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_cdf_org REFERENCES tenancy.organizations(id),
        report_id       NVARCHAR(64)     NOT NULL,
        rule_no         NVARCHAR(50)     NOT NULL,
        flag            NVARCHAR(50)     NULL,
        remark          NVARCHAR(500)    NULL,
        deviation_level NVARCHAR(20)     NULL,
        updated_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_cdf_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_daily_flags_report' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_control_daily_flags'))
    CREATE INDEX IX_fCreditGPT_daily_flags_report ON dbo.fCreditGPT_control_daily_flags(report_id, rule_no);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_reports', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_reports (
        id              INT              IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_reports PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_rep_org REFERENCES tenancy.organizations(id),
        case_id         NVARCHAR(100)    NOT NULL,
        report_type     NVARCHAR(200)    NOT NULL,
        report_path     NVARCHAR(1000)   NOT NULL,
        generated_at    DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_rep_at DEFAULT SYSUTCDATETIME(),
        generated_by    NVARCHAR(200)    NOT NULL CONSTRAINT DF_fCreditGPT_rep_by DEFAULT N'system',
        agent_type      NVARCHAR(100)    NULL,
        run_id          NVARCHAR(128)    NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fCreditGPT_reports_case' AND object_id = OBJECT_ID(N'dbo.fCreditGPT_reports'))
    CREATE INDEX IX_fCreditGPT_reports_case ON dbo.fCreditGPT_reports(case_id, run_id);
GO

IF OBJECT_ID(N'dbo.fCreditGPT_chat_sessions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_chat_sessions (
        id              BIGINT           IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_chat_sessions PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_csess_org REFERENCES tenancy.organizations(id),
        user_id         UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fCreditGPT_csess_user REFERENCES iam.users(id),
        legacy_user_ref NVARCHAR(200)    NULL,
        workflow_id     INT              NULL     CONSTRAINT FK_fCreditGPT_csess_wf REFERENCES dbo.fCreditGPT_workflows(id),
        session_title   NVARCHAR(510)    NULL,
        status          NVARCHAR(40)     NOT NULL CONSTRAINT DF_fCreditGPT_csess_status DEFAULT N'ACTIVE',
        created_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_csess_created DEFAULT SYSUTCDATETIME(),
        updated_at      DATETIME2(3)     NOT NULL CONSTRAINT DF_fCreditGPT_csess_updated DEFAULT SYSUTCDATETIME()
    );
END;
GO

IF OBJECT_ID(N'dbo.fCreditGPT_chat_messages', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fCreditGPT_chat_messages (
        id          BIGINT        IDENTITY(1,1) NOT NULL CONSTRAINT PK_fCreditGPT_chat_messages PRIMARY KEY,
        session_id  BIGINT        NOT NULL CONSTRAINT FK_fCreditGPT_cmsg_sess REFERENCES dbo.fCreditGPT_chat_sessions(id) ON DELETE CASCADE,
        sender      NVARCHAR(32)  NOT NULL,
        message     NVARCHAR(MAX) NOT NULL,
        token_count INT           NULL,
        created_at  DATETIME2(3)  NOT NULL CONSTRAINT DF_fCreditGPT_cmsg_created DEFAULT SYSUTCDATETIME()
    );
END;
GO
