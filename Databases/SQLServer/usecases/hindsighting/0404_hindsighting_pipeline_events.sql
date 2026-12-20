-- FinKosh Credit Hindsighting: Credit Hindsighting live agent activity feed (pipeline_events).
-- GENERATED from Application/Usecases/CreditHindsighting/Database/schema.py. Do not edit by hand:
-- change schema.py and add a new migration. Tables are dbo.fHind_<Table>, columns are camelCase.

-- Live agent activity feed: one row per stage/subagent step so the admin UI can show which case is processing and what each agent is doing.
IF OBJECT_ID(N'dbo.fHind_PipelineEvents', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_PipelineEvents (
        eventId                    INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NULL CONSTRAINT FK_fHind_PipelineEvents_caseId REFERENCES dbo.fHind_Cases(caseId),
        jobId                      NVARCHAR(40)      NULL,
        stage                      NVARCHAR(40)      NOT NULL,
        agent                      NVARCHAR(80)      NULL,
        kind                       NVARCHAR(30)      NOT NULL,
        message                    NVARCHAR(MAX)     NULL,
        detailJson                 NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_PipelineEvents_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_PipelineEvents PRIMARY KEY (eventId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_PipelineEvents_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_PipelineEvents'))
    CREATE INDEX IX_fHind_PipelineEvents_caseId ON dbo.fHind_PipelineEvents (caseId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_PipelineEvents_stage' AND object_id = OBJECT_ID(N'dbo.fHind_PipelineEvents'))
    CREATE INDEX IX_fHind_PipelineEvents_stage ON dbo.fHind_PipelineEvents (stage);
GO
