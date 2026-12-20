-- FinKosh Credit Hindsighting: Credit Hindsighting masters: partners, loan types, document masters, canonical fields and rule masters.
-- GENERATED from Application/Usecases/CreditHindsighting/Database/schema.py. Do not edit by hand:
-- change schema.py and add a new migration. Tables are dbo.fHind_<Table>, columns are camelCase.

-- Partner master (Airtel, Groww, PEL, PP_*, KIFS ...).
IF OBJECT_ID(N'dbo.fHind_Partners', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_Partners (
        partnerId                  INT IDENTITY(1,1) NOT NULL,
        partnerCode                NVARCHAR(80)      NOT NULL,
        partnerName                NVARCHAR(200)     NULL,
        isActive                   BIT               NOT NULL CONSTRAINT DF_fHind_Partners_isActive DEFAULT 1,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_Partners_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_Partners PRIMARY KEY (partnerId),
        CONSTRAINT UQ_fHind_Partners_1 UNIQUE (partnerCode)
    );
END;
GO

-- Loan type / product master (HL, LAP, PL, KFS ...).
IF OBJECT_ID(N'dbo.fHind_LoanTypes', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_LoanTypes (
        loanTypeId                 INT IDENTITY(1,1) NOT NULL,
        loanTypeCode               NVARCHAR(40)      NOT NULL,
        description                NVARCHAR(400)     NULL,
        isActive                   BIT               NOT NULL CONSTRAINT DF_fHind_LoanTypes_isActive DEFAULT 1,
        CONSTRAINT PK_fHind_LoanTypes PRIMARY KEY (loanTypeId),
        CONSTRAINT UQ_fHind_LoanTypes_1 UNIQUE (loanTypeCode)
    );
END;
GO

-- Document types (Real time Hindsighting rule.xlsx -> Document list Master).
IF OBJECT_ID(N'dbo.fHind_DocumentMaster', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_DocumentMaster (
        documentId                 NVARCHAR(40)      NOT NULL,
        documentCategory           NVARCHAR(120)     NULL,
        documentName               NVARCHAR(200)     NOT NULL,
        documentKeywords           NVARCHAR(MAX)     NULL,
        documentDescription        NVARCHAR(MAX)     NULL,
        applicableApplicant        NVARCHAR(40)      NULL,
        applicableCoApplicant      NVARCHAR(40)      NULL,
        applicableSalaried         NVARCHAR(40)      NULL,
        applicableSelfEmployed     NVARCHAR(40)      NULL,
        vernacular                 NVARCHAR(40)      NULL,
        documentType               NVARCHAR(80)      NULL,
        extractionTool             NVARCHAR(80)      NULL,
        documentSource             NVARCHAR(80)      NULL,
        documentTableName          NVARCHAR(200)     NULL,
        descriptionVersion         NVARCHAR(MAX)     NULL,
        pageRange                  NVARCHAR(80)      NULL,
        documentSize               NVARCHAR(80)      NULL,
        documentExtension          NVARCHAR(200)     NULL,
        regex                      NVARCHAR(MAX)     NULL,
        isActive                   BIT               NOT NULL CONSTRAINT DF_fHind_DocumentMaster_isActive DEFAULT 1,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_DocumentMaster_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_DocumentMaster PRIMARY KEY (documentId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentMaster_documentName' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentMaster'))
    CREATE INDEX IX_fHind_DocumentMaster_documentName ON dbo.fHind_DocumentMaster (documentName);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentMaster_documentCategory' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentMaster'))
    CREATE INDEX IX_fHind_DocumentMaster_documentCategory ON dbo.fHind_DocumentMaster (documentCategory);
GO

-- Fields expected per document type (rule.xlsx -> Document Field Master). canonical_field_name is the <Source>_<Field> target the extractor should emit for the rule engine.
IF OBJECT_ID(N'dbo.fHind_DocumentFieldMaster', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_DocumentFieldMaster (
        fieldId                    NVARCHAR(60)      NOT NULL,
        documentId                 NVARCHAR(40)      NULL CONSTRAINT FK_fHind_DocumentFieldMaster_documentId REFERENCES dbo.fHind_DocumentMaster(documentId),
        documentName               NVARCHAR(200)     NULL,
        fieldLabel                 NVARCHAR(200)     NULL,
        fieldColumnName            NVARCHAR(120)     NULL,
        canonicalFieldName         NVARCHAR(120)     NULL,
        dataType                   NVARCHAR(20)      NULL,
        isRequired                 BIT               NOT NULL CONSTRAINT DF_fHind_DocumentFieldMaster_isRequired DEFAULT 0,
        fieldDescription           NVARCHAR(MAX)     NULL,
        descriptionVersion         NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_DocumentFieldMaster_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_DocumentFieldMaster PRIMARY KEY (fieldId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentFieldMaster_documentId' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentFieldMaster'))
    CREATE INDEX IX_fHind_DocumentFieldMaster_documentId ON dbo.fHind_DocumentFieldMaster (documentId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentFieldMaster_fieldColumnName' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentFieldMaster'))
    CREATE INDEX IX_fHind_DocumentFieldMaster_fieldColumnName ON dbo.fHind_DocumentFieldMaster (fieldColumnName);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DocumentFieldMaster_canonicalFieldName' AND object_id = OBJECT_ID(N'dbo.fHind_DocumentFieldMaster'))
    CREATE INDEX IX_fHind_DocumentFieldMaster_canonicalFieldName ON dbo.fHind_DocumentFieldMaster (canonicalFieldName);
GO

-- Every field the rule engine can resolve, named <Source>_<Field> (Vital Fields List + document fields). Drives extraction prompts and the admin data-entry form.
IF OBJECT_ID(N'dbo.fHind_CanonicalFieldMaster', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_CanonicalFieldMaster (
        fieldName                  NVARCHAR(120)     NOT NULL,
        displayName                NVARCHAR(200)     NULL,
        fieldGroup                 NVARCHAR(80)      NULL,
        dataType                   NVARCHAR(20)      NULL CONSTRAINT DF_fHind_CanonicalFieldMaster_dataType DEFAULT 'TEXT',
        sourceSystem               NVARCHAR(40)      NULL,
        sourceDocumentId           NVARCHAR(40)      NULL CONSTRAINT FK_fHind_CanonicalFieldMaster_sourceDocumentId REFERENCES dbo.fHind_DocumentMaster(documentId),
        adminSection               NVARCHAR(80)      NULL,
        adminEditable              BIT               NOT NULL CONSTRAINT DF_fHind_CanonicalFieldMaster_adminEditable DEFAULT 0,
        sortOrder                  INT               NULL,
        isActive                   BIT               NOT NULL CONSTRAINT DF_fHind_CanonicalFieldMaster_isActive DEFAULT 1,
        description                NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_CanonicalFieldMaster_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_CanonicalFieldMaster PRIMARY KEY (fieldName)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_CanonicalFieldMaster_sourceDocumentId' AND object_id = OBJECT_ID(N'dbo.fHind_CanonicalFieldMaster'))
    CREATE INDEX IX_fHind_CanonicalFieldMaster_sourceDocumentId ON dbo.fHind_CanonicalFieldMaster (sourceDocumentId);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_CanonicalFieldMaster_adminSection' AND object_id = OBJECT_ID(N'dbo.fHind_CanonicalFieldMaster'))
    CREATE INDEX IX_fHind_CanonicalFieldMaster_adminSection ON dbo.fHind_CanonicalFieldMaster (adminSection);
GO

-- Legacy/variant field spellings -> canonical <Source>_<Field> name. Rule scripts keep their original {Jarvis_Name}-style tokens; these aliases resolve them. field_name is a logical ref to canonical_field_master (no FK: masters are REPLACE-seeded).
IF OBJECT_ID(N'dbo.fHind_FieldAliases', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_FieldAliases (
        aliasName                  NVARCHAR(160)     NOT NULL,
        fieldName                  NVARCHAR(120)     NOT NULL,
        aliasKind                  NVARCHAR(40)      NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_FieldAliases_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_FieldAliases PRIMARY KEY (aliasName)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_FieldAliases_fieldName' AND object_id = OBJECT_ID(N'dbo.fHind_FieldAliases'))
    CREATE INDEX IX_fHind_FieldAliases_fieldName ON dbo.fHind_FieldAliases (fieldName);
GO

-- Parent rules (RULEMASteR -> Parent_Rule_Master).
IF OBJECT_ID(N'dbo.fHind_ParentRuleMaster', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_ParentRuleMaster (
        ruleRowId                  INT IDENTITY(1,1) NOT NULL,
        ruleNumber                 NVARCHAR(60)      NOT NULL,
        fieldName                  NVARCHAR(200)     NULL,
        source1                    NVARCHAR(MAX)     NULL,
        source2                    NVARCHAR(MAX)     NULL,
        matchCriteria              NVARCHAR(200)     NULL,
        remarks                    NVARCHAR(MAX)     NULL,
        status                     NVARCHAR(20)      NULL,
        sourceColumns              NVARCHAR(MAX)     NULL,
        scriptCondition            NVARCHAR(MAX)     NULL,
        sourceValueNotEqualsTo     NVARCHAR(MAX)     NULL,
        svnetScript                NVARCHAR(MAX)     NULL,
        loanType                   NVARCHAR(60)      NULL,
        kycDiscrepancy             NVARCHAR(60)      NULL,
        excludedPartners           NVARCHAR(MAX)     NULL,
        rawRow                     NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_ParentRuleMaster_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_ParentRuleMaster PRIMARY KEY (ruleRowId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ParentRuleMaster_ruleNumber' AND object_id = OBJECT_ID(N'dbo.fHind_ParentRuleMaster'))
    CREATE INDEX IX_fHind_ParentRuleMaster_ruleNumber ON dbo.fHind_ParentRuleMaster (ruleNumber);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ParentRuleMaster_status' AND object_id = OBJECT_ID(N'dbo.fHind_ParentRuleMaster'))
    CREATE INDEX IX_fHind_ParentRuleMaster_status ON dbo.fHind_ParentRuleMaster (status);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ParentRuleMaster_kycDiscrepancy' AND object_id = OBJECT_ID(N'dbo.fHind_ParentRuleMaster'))
    CREATE INDEX IX_fHind_ParentRuleMaster_kycDiscrepancy ON dbo.fHind_ParentRuleMaster (kycDiscrepancy);
GO

-- Partner-specific rules with thresholds (RULEMASteR -> Child_Rule_Master).
IF OBJECT_ID(N'dbo.fHind_ChildRuleMaster', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_ChildRuleMaster (
        ruleRowId                  INT IDENTITY(1,1) NOT NULL,
        ruleNumber                 NVARCHAR(60)      NOT NULL,
        fieldName                  NVARCHAR(200)     NULL,
        source1                    NVARCHAR(MAX)     NULL,
        source2                    NVARCHAR(MAX)     NULL,
        matchCriteria              NVARCHAR(200)     NULL,
        remarks                    NVARCHAR(MAX)     NULL,
        partner                    NVARCHAR(80)      NULL,
        minValue                   NVARCHAR(80)      NULL,
        maxValue                   NVARCHAR(80)      NULL,
        percentage                 NVARCHAR(80)      NULL,
        value                      NVARCHAR(400)     NULL,
        countFlag                  NVARCHAR(40)      NULL,
        flag                       NVARCHAR(40)      NULL,
        gst                        NVARCHAR(40)      NULL,
        status                     NVARCHAR(20)      NULL,
        sourceColumns              NVARCHAR(MAX)     NULL,
        scriptCondition            NVARCHAR(MAX)     NULL,
        sourceValueNotEqualsTo     NVARCHAR(MAX)     NULL,
        svnetScript                NVARCHAR(MAX)     NULL,
        loanType                   NVARCHAR(60)      NULL,
        kycDiscrepancy             NVARCHAR(60)      NULL,
        rawRow                     NVARCHAR(MAX)     NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_ChildRuleMaster_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_ChildRuleMaster PRIMARY KEY (ruleRowId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ChildRuleMaster_ruleNumber' AND object_id = OBJECT_ID(N'dbo.fHind_ChildRuleMaster'))
    CREATE INDEX IX_fHind_ChildRuleMaster_ruleNumber ON dbo.fHind_ChildRuleMaster (ruleNumber);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ChildRuleMaster_partner' AND object_id = OBJECT_ID(N'dbo.fHind_ChildRuleMaster'))
    CREATE INDEX IX_fHind_ChildRuleMaster_partner ON dbo.fHind_ChildRuleMaster (partner);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_ChildRuleMaster_status' AND object_id = OBJECT_ID(N'dbo.fHind_ChildRuleMaster'))
    CREATE INDEX IX_fHind_ChildRuleMaster_status ON dbo.fHind_ChildRuleMaster (status);
GO

-- Historical per-case rule remarks (RULEMASteR -> Daily_Remark).
IF OBJECT_ID(N'dbo.fHind_DailyRemarks', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fHind_DailyRemarks (
        remarkId                   INT IDENTITY(1,1) NOT NULL,
        partnerLoanId              NVARCHAR(80)      NULL,
        ruleNumber                 NVARCHAR(60)      NULL,
        processingStage            NVARCHAR(80)      NULL,
        remark                     NVARCHAR(MAX)     NULL,
        insertDatetime             NVARCHAR(40)      NULL,
        partnerId                  NVARCHAR(80)      NULL,
        loanType                   NVARCHAR(60)      NULL,
        discrepancy                NVARCHAR(MAX)     NULL,
        discrepancyCategory        NVARCHAR(120)     NULL,
        kycDiscrepancy             NVARCHAR(60)      NULL,
        createdAt                  DATETIME2(3)      NOT NULL CONSTRAINT DF_fHind_DailyRemarks_createdAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_fHind_DailyRemarks PRIMARY KEY (remarkId)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fHind_DailyRemarks_partnerLoanId' AND object_id = OBJECT_ID(N'dbo.fHind_DailyRemarks'))
    CREATE INDEX IX_fHind_DailyRemarks_partnerLoanId ON dbo.fHind_DailyRemarks (partnerLoanId);
GO
