-- FinKosh Credit Hindsighting: Field-master v2: <Source>_<Field> canonical naming - document_field_master.canonicalFieldName, canonical_field_master display/source/admin columns, and the field_aliases table.
-- GENERATED from Application/Usecases/CreditHindsighting/Database/schema.py. Do not edit by hand:
-- change schema.py and add a new migration. Tables are dbo.fHind_<Table>, columns are camelCase.

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'displayName') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD displayName NVARCHAR(200) NULL;
GO

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'sourceSystem') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD sourceSystem NVARCHAR(40) NULL;
GO

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'sourceDocumentId') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD sourceDocumentId NVARCHAR(40) NULL;
GO

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'adminSection') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD adminSection NVARCHAR(80) NULL;
GO

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'adminEditable') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD adminEditable BIT NULL CONSTRAINT DF_fHind_CanonicalFieldMaster_adminEditable DEFAULT 0;
GO

UPDATE dbo.fHind_CanonicalFieldMaster SET adminEditable = 0 WHERE adminEditable IS NULL;
GO

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'sortOrder') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD sortOrder INT NULL;
GO

IF COL_LENGTH(N'dbo.fHind_CanonicalFieldMaster', N'isActive') IS NULL
    ALTER TABLE dbo.fHind_CanonicalFieldMaster ADD isActive BIT NULL CONSTRAINT DF_fHind_CanonicalFieldMaster_isActive DEFAULT 1;
GO

UPDATE dbo.fHind_CanonicalFieldMaster SET isActive = 1 WHERE isActive IS NULL;
GO

IF COL_LENGTH(N'dbo.fHind_DocumentFieldMaster', N'canonicalFieldName') IS NULL
    ALTER TABLE dbo.fHind_DocumentFieldMaster ADD canonicalFieldName NVARCHAR(120) NULL;
GO

IF COL_LENGTH(N'dbo.fHind_DocumentFieldMaster', N'dataType') IS NULL
    ALTER TABLE dbo.fHind_DocumentFieldMaster ADD dataType NVARCHAR(20) NULL;
GO

IF COL_LENGTH(N'dbo.fHind_DocumentFieldMaster', N'isRequired') IS NULL
    ALTER TABLE dbo.fHind_DocumentFieldMaster ADD isRequired BIT NULL CONSTRAINT DF_fHind_DocumentFieldMaster_isRequired DEFAULT 0;
GO

UPDATE dbo.fHind_DocumentFieldMaster SET isRequired = 0 WHERE isRequired IS NULL;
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
