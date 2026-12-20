-- FinKosh Credit Hindsighting: Credit Hindsighting processing: cases, parties, DMS documents, extraction, VKYC, rule executions, discrepancies, logs, analytics.
-- GENERATED from Application/Usecases/CreditHindsighting/Database/schema.py. Do not edit by hand:
-- change schema.py and add a new migration. Tables are dbo.fHind_<Table>, columns are camelCase.

-- A loan case under hindsight (LOS application + LMS disbursement).
IF OBJECT_ID(N'dbo.fHind_Cases', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_Cases (
        caseId                     NVARCHAR(80)      NOT NULL,
        partnerLoanId              NVARCHAR(80)      NULL,
        partnerId                  INT               NULL CONSTRAINT FK_fHind_Cases_partnerId REFERENCES dbo.fHind_Partners(partnerId),
        loanType                   NVARCHAR(60)      NULL,
        productId                  NVARCHAR(80)      NULL,
        disbursementDate           NVARCHAR(40)      NULL,
        loanAmount                 FLOAT             NULL,
        currency                   NVARCHAR(10)      NULL CONSTRAINT DF_fHind_Cases_currency DEFAULT 'INR',
        applicantCount             INT               NULL,
        status                     NVARCHAR(40)      NULL CONSTRAINT DF_fHind_Cases_status DEFAULT 'intake',
        batchId                    NVARCHAR(80)      NULL,
        sourceSystem               NVARCHAR(40)      NULL,
        customerName               NVARCHAR(200)     NULL,
        branch                     NVARCHAR(120)     NULL,
        tenureMonths               INT               NULL,
        emiAmount                  FLOAT             NULL,
        interestRate               FLOAT             NULL,
        storageDir                 NVARCHAR(MAX)     NULL,
        createdBy                  NVARCHAR(200)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_Cases_createdAt DEFAULT SYSUTCDATETIME(),
        updatedAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_Cases_updatedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_Cases PRIMARY KEY (caseId),
        CONSTRAINT UQ_fHind_Cases_1 UNIQUE (partnerLoanId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_Cases_partnerId' AND object_id = OBJECT_ID(N'dbo.fHind_Cases'))
    CREATE INDEX IX_fHind_Cases_partnerId ON dbo.fHind_Cases (partnerId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_Cases_status' AND object_id = OBJECT_ID(N'dbo.fHind_Cases'))
    CREATE INDEX IX_fHind_Cases_status ON dbo.fHind_Cases (status);
GO

-- Parties on a case: CASE pseudo-party, Applicant, Co-Applicant, Guarantor.
IF OBJECT_ID(N'dbo.fHind_CaseParties', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_CaseParties (
        partyId                    INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_CaseParties_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyType                  NVARCHAR(40)      NOT NULL,
        partyIndex                 INT               NULL CONSTRAINT DF_fHind_CaseParties_partyIndex DEFAULT 0,
        fullName                   NVARCHAR(200)     NULL,
        dob                        NVARCHAR(40)      NULL,
        gender                     NVARCHAR(20)      NULL,
        mobile                     NVARCHAR(40)      NULL,
        poiType                    NVARCHAR(40)      NULL,
        poiNumber                  NVARCHAR(80)      NULL,
        CONSTRAINT PK_fHind_CaseParties PRIMARY KEY (partyId),
        CONSTRAINT UQ_fHind_CaseParties_1 UNIQUE (caseId, partyType, partyIndex)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_CaseParties_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_CaseParties'))
    CREATE INDEX IX_fHind_CaseParties_caseId ON dbo.fHind_CaseParties (caseId);
GO

-- Raw LOS / LMS / Bureau / Dedupe / Regulatory / NSDL / VKYC payloads.
IF OBJECT_ID(N'dbo.fHind_SourcePayloads', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_SourcePayloads (
        payloadId                  INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_SourcePayloads_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyId                    INT               NULL CONSTRAINT FK_fHind_SourcePayloads_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        sourceSystem               NVARCHAR(40)      NOT NULL,
        endpoint                   NVARCHAR(120)     NULL,
        payloadJson                NVARCHAR(MAX)     NULL,
        statusCode                 INT               NULL,
        fetchedAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_SourcePayloads_fetchedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_SourcePayloads PRIMARY KEY (payloadId),
        CONSTRAINT UQ_fHind_SourcePayloads_1 UNIQUE (caseId, sourceSystem, endpoint, partyId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_SourcePayloads_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_SourcePayloads'))
    CREATE INDEX IX_fHind_SourcePayloads_caseId ON dbo.fHind_SourcePayloads (caseId);
GO

-- Documents held in the DMS for a case.
IF OBJECT_ID(N'dbo.fHind_Documents', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_Documents (
        docRowId                   INT IDENTITY(1,1) NOT NULL,
        docId                      NVARCHAR(80)      NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_Documents_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyId                    INT               NULL CONSTRAINT FK_fHind_Documents_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        documentId                 NVARCHAR(40)      NULL CONSTRAINT FK_fHind_Documents_documentId REFERENCES dbo.fHind_DocumentMaster(documentId),
        fileName                   NVARCHAR(400)     NOT NULL,
        fileType                   NVARCHAR(20)      NULL,
        storageUri                 NVARCHAR(MAX)     NULL,
        checksum                   NVARCHAR(80)      NULL,
        pageCount                  INT               NULL,
        classificationConfidence   FLOAT             NULL,
        classificationMethod       NVARCHAR(40)      NULL,
        status                     NVARCHAR(40)      NULL CONSTRAINT DF_fHind_Documents_status DEFAULT 'downloaded',
        uploadedBy                 NVARCHAR(200)     NULL,
        sizeBytes                  BIGINT            NULL,
        uploadedAt                 DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_Documents_uploadedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_Documents PRIMARY KEY (docRowId),
        CONSTRAINT UQ_fHind_Documents_1 UNIQUE (caseId, fileName)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_Documents_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_Documents'))
    CREATE INDEX IX_fHind_Documents_caseId ON dbo.fHind_Documents (caseId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_Documents_documentId' AND object_id = OBJECT_ID(N'dbo.fHind_Documents'))
    CREATE INDEX IX_fHind_Documents_documentId ON dbo.fHind_Documents (documentId);
GO

-- Per-page text for PDFs and images.
IF OBJECT_ID(N'dbo.fHind_DocumentPages', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_DocumentPages (
        pageId                     INT IDENTITY(1,1) NOT NULL,
        docRowId                   INT               NOT NULL CONSTRAINT FK_fHind_DocumentPages_docRowId REFERENCES dbo.fHind_Documents(docRowId),
        pageNo                     INT               NOT NULL,
        ocrText                    NVARCHAR(MAX)     NULL,
        ocrConfidence              FLOAT             NULL,
        CONSTRAINT PK_fHind_DocumentPages PRIMARY KEY (pageId),
        CONSTRAINT UQ_fHind_DocumentPages_1 UNIQUE (docRowId, pageNo)
    );
END;
GO

-- Every extraction pass per document.
IF OBJECT_ID(N'dbo.fHind_DocumentProcessing', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_DocumentProcessing (
        procId                     INT IDENTITY(1,1) NOT NULL,
        docRowId                   INT               NOT NULL CONSTRAINT FK_fHind_DocumentProcessing_docRowId REFERENCES dbo.fHind_Documents(docRowId),
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_DocumentProcessing_caseId REFERENCES dbo.fHind_Cases(caseId),
        stage                      NVARCHAR(40)      NOT NULL,
        extractor                  NVARCHAR(80)      NULL,
        modelVersion               NVARCHAR(120)     NULL,
        status                     NVARCHAR(40)      NOT NULL,
        confidence                 FLOAT             NULL,
        errorMessage               NVARCHAR(MAX)     NULL,
        startedAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_DocumentProcessing_startedAt DEFAULT SYSUTCDATETIME(),
        finishedAt                 NVARCHAR(40)      NULL,
        CONSTRAINT PK_fHind_DocumentProcessing PRIMARY KEY (procId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentProcessing_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentProcessing'))
    CREATE INDEX IX_fHind_DocumentProcessing_caseId ON dbo.fHind_DocumentProcessing (caseId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentProcessing_docRowId' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentProcessing'))
    CREATE INDEX IX_fHind_DocumentProcessing_docRowId ON dbo.fHind_DocumentProcessing (docRowId);
GO

-- Raw extraction layer: one row per extracted value.
IF OBJECT_ID(N'dbo.fHind_ExtractedFields', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_ExtractedFields (
        fieldRowId                 INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_ExtractedFields_caseId REFERENCES dbo.fHind_Cases(caseId),
        docRowId                   INT               NULL CONSTRAINT FK_fHind_ExtractedFields_docRowId REFERENCES dbo.fHind_Documents(docRowId),
        partyId                    INT               NULL CONSTRAINT FK_fHind_ExtractedFields_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        documentId                 NVARCHAR(40)      NULL,
        fieldName                  NVARCHAR(120)     NOT NULL,
        fieldValue                 NVARCHAR(MAX)     NULL,
        confidence                 FLOAT             NULL,
        extractor                  NVARCHAR(80)      NULL,
        modelVersion               NVARCHAR(200)     NULL,
        extractedAt                DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_ExtractedFields_extractedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_ExtractedFields PRIMARY KEY (fieldRowId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ExtractedFields_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_ExtractedFields'))
    CREATE INDEX IX_fHind_ExtractedFields_caseId ON dbo.fHind_ExtractedFields (caseId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ExtractedFields_caseId_fieldName' AND object_id = OBJECT_ID(N'dbo.fHind_ExtractedFields'))
    CREATE INDEX IX_fHind_ExtractedFields_caseId_fieldName ON dbo.fHind_ExtractedFields (caseId, fieldName);
GO

-- Resolved value per (party, field): the join point for rule evaluation.
IF OBJECT_ID(N'dbo.fHind_CanonicalFields', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_CanonicalFields (
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_CanonicalFields_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyId                    INT               NOT NULL CONSTRAINT FK_fHind_CanonicalFields_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        fieldName                  NVARCHAR(120)     NOT NULL,
        fieldValue                 NVARCHAR(MAX)     NULL,
        sourceType                 NVARCHAR(40)      NULL,
        sourceRef                  NVARCHAR(200)     NULL,
        matchScore                 FLOAT             NULL,
        updatedAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_CanonicalFields_updatedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_CanonicalFields PRIMARY KEY (caseId, partyId, fieldName)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_CanonicalFields_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_CanonicalFields'))
    CREATE INDEX IX_fHind_CanonicalFields_caseId ON dbo.fHind_CanonicalFields (caseId);
GO

-- Video KYC sessions.
IF OBJECT_ID(N'dbo.fHind_VkycSessions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_VkycSessions (
        vkycId                     INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_VkycSessions_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyId                    INT               NULL CONSTRAINT FK_fHind_VkycSessions_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        videoDocRowId              INT               NULL CONSTRAINT FK_fHind_VkycSessions_videoDocRowId REFERENCES dbo.fHind_Documents(docRowId),
        durationSec                FLOAT             NULL,
        recordedAt                 NVARCHAR(40)      NULL,
        status                     NVARCHAR(40)      NULL CONSTRAINT DF_fHind_VkycSessions_status DEFAULT 'pending',
        CONSTRAINT PK_fHind_VkycSessions PRIMARY KEY (vkycId)
    );
END;
GO

-- Automated VKYC analysis results.
IF OBJECT_ID(N'dbo.fHind_VkycAnalysis', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_VkycAnalysis (
        analysisId                 INT IDENTITY(1,1) NOT NULL,
        vkycId                     INT               NOT NULL CONSTRAINT FK_fHind_VkycAnalysis_vkycId REFERENCES dbo.fHind_VkycSessions(vkycId),
        livenessScore              FLOAT             NULL,
        faceMatchScore             FLOAT             NULL,
        spokenName                 NVARCHAR(200)     NULL,
        spokenDob                  NVARCHAR(40)      NULL,
        spokenAddress              NVARCHAR(MAX)     NULL,
        tamperFlag                 INT               NULL CONSTRAINT DF_fHind_VkycAnalysis_tamperFlag DEFAULT 0,
        deepfakeScore              FLOAT             NULL,
        keyframesJson              NVARCHAR(MAX)     NULL,
        verdict                    NVARCHAR(40)      NULL,
        detailJson                 NVARCHAR(MAX)     NULL,
        analyzedAt                 DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_VkycAnalysis_analyzedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_VkycAnalysis PRIMARY KEY (analysisId)
    );
END;
GO

-- One row per rule, per party, per evaluation run.
IF OBJECT_ID(N'dbo.fHind_RuleExecutions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_RuleExecutions (
        execId                     INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_RuleExecutions_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyId                    INT               NULL CONSTRAINT FK_fHind_RuleExecutions_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        ruleMasterType             NVARCHAR(20)      NOT NULL,
        ruleRowId                  INT               NOT NULL,
        ruleNumber                 NVARCHAR(60)      NOT NULL,
        applicable                 INT               NULL CONSTRAINT DF_fHind_RuleExecutions_applicable DEFAULT 1,
        skipReason                 NVARCHAR(MAX)     NULL,
        src1Value                  NVARCHAR(MAX)     NULL,
        src2Value                  NVARCHAR(MAX)     NULL,
        matchScore                 FLOAT             NULL,
        result                     NVARCHAR(20)      NULL,
        remark                     NVARCHAR(MAX)     NULL,
        evaluatedAt                DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_RuleExecutions_evaluatedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_RuleExecutions PRIMARY KEY (execId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_RuleExecutions_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_RuleExecutions'))
    CREATE INDEX IX_fHind_RuleExecutions_caseId ON dbo.fHind_RuleExecutions (caseId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_RuleExecutions_ruleNumber' AND object_id = OBJECT_ID(N'dbo.fHind_RuleExecutions'))
    CREATE INDEX IX_fHind_RuleExecutions_ruleNumber ON dbo.fHind_RuleExecutions (ruleNumber);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_RuleExecutions_result' AND object_id = OBJECT_ID(N'dbo.fHind_RuleExecutions'))
    CREATE INDEX IX_fHind_RuleExecutions_result ON dbo.fHind_RuleExecutions (result);
GO

-- Discrepancies raised from failed rules.
IF OBJECT_ID(N'dbo.fHind_Discrepancies', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_Discrepancies (
        discId                     INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NOT NULL CONSTRAINT FK_fHind_Discrepancies_caseId REFERENCES dbo.fHind_Cases(caseId),
        partyId                    INT               NULL CONSTRAINT FK_fHind_Discrepancies_partyId REFERENCES dbo.fHind_CaseParties(partyId),
        ruleNumber                 NVARCHAR(60)      NULL,
        ruleRowId                  INT               NULL,
        ruleMasterType             NVARCHAR(20)      NULL,
        discrepancyType            NVARCHAR(60)      NULL,
        severity                   NVARCHAR(20)      NULL CONSTRAINT DF_fHind_Discrepancies_severity DEFAULT 'medium',
        status                     NVARCHAR(20)      NULL CONSTRAINT DF_fHind_Discrepancies_status DEFAULT 'open',
        evidenceJson               NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_Discrepancies_createdAt DEFAULT SYSUTCDATETIME(),
        resolvedAt                 NVARCHAR(40)      NULL,
        CONSTRAINT PK_fHind_Discrepancies PRIMARY KEY (discId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_Discrepancies_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_Discrepancies'))
    CREATE INDEX IX_fHind_Discrepancies_caseId ON dbo.fHind_Discrepancies (caseId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_Discrepancies_status' AND object_id = OBJECT_ID(N'dbo.fHind_Discrepancies'))
    CREATE INDEX IX_fHind_Discrepancies_status ON dbo.fHind_Discrepancies (status);
GO

-- Stage log and exception buckets (NOT_PROCESSED / INCORRECT_OUTPUT ...).
IF OBJECT_ID(N'dbo.fHind_ProcessingLog', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_ProcessingLog (
        logId                      INT IDENTITY(1,1) NOT NULL,
        caseId                     NVARCHAR(80)      NULL CONSTRAINT FK_fHind_ProcessingLog_caseId REFERENCES dbo.fHind_Cases(caseId),
        stage                      NVARCHAR(40)      NOT NULL,
        status                     NVARCHAR(40)      NOT NULL,
        errorType                  NVARCHAR(60)      NULL,
        errorMessage               NVARCHAR(MAX)     NULL,
        ticketRef                  NVARCHAR(80)      NULL,
        durationMs                 INT               NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_ProcessingLog_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_ProcessingLog PRIMARY KEY (logId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ProcessingLog_caseId' AND object_id = OBJECT_ID(N'dbo.fHind_ProcessingLog'))
    CREATE INDEX IX_fHind_ProcessingLog_caseId ON dbo.fHind_ProcessingLog (caseId);
GO

-- Daily partner x loan-type rollup.
IF OBJECT_ID(N'dbo.fHind_AnalyticsDaily', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_AnalyticsDaily (
        statId                     INT IDENTITY(1,1) NOT NULL,
        statDate                   NVARCHAR(20)      NOT NULL,
        partnerId                  INT               NULL,
        loanType                   NVARCHAR(60)      NULL,
        totalCases                 INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_totalCases DEFAULT 0,
        rulesEvaluated             INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_rulesEvaluated DEFAULT 0,
        passCount                  INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_passCount DEFAULT 0,
        failCount                  INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_failCount DEFAULT 0,
        errorPct                   FLOAT             NULL,
        kycDiscCount               INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_kycDiscCount DEFAULT 0,
        nonKycDiscCount            INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_nonKycDiscCount DEFAULT 0,
        missingDocCount            INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_missingDocCount DEFAULT 0,
        vkycFailCount              INT               NULL CONSTRAINT DF_fHind_AnalyticsDaily_vkycFailCount DEFAULT 0,
        avgConfidence              FLOAT             NULL,
        CONSTRAINT PK_fHind_AnalyticsDaily PRIMARY KEY (statId),
        CONSTRAINT UQ_fHind_AnalyticsDaily_1 UNIQUE (statDate, partnerId, loanType)
    );
END;
GO

-- Audit trail for loads, evaluations and verdicts.
IF OBJECT_ID(N'dbo.fHind_AuditLog', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_AuditLog (
        auditId                    INT IDENTITY(1,1) NOT NULL,
        entity                     NVARCHAR(80)      NOT NULL,
        entityId                   NVARCHAR(120)     NULL,
        action                     NVARCHAR(60)      NOT NULL,
        actor                      NVARCHAR(200)     NULL CONSTRAINT DF_fHind_AuditLog_actor DEFAULT 'system',
        detailJson                 NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_AuditLog_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_AuditLog PRIMARY KEY (auditId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_AuditLog_entity_entityId' AND object_id = OBJECT_ID(N'dbo.fHind_AuditLog'))
    CREATE INDEX IX_fHind_AuditLog_entity_entityId ON dbo.fHind_AuditLog (entity, entityId);
GO
