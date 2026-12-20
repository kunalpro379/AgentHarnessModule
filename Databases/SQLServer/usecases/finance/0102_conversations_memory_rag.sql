-- FinKosh Finance Usecase: Conversations, messages, thread attachments, memory tiers & versioned RAG knowledge base.

IF OBJECT_ID(N'dbo.fFinance_conversations', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_conversations (
        id              NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_conversations PRIMARY KEY,
        organization_id UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_conv_org REFERENCES tenancy.organizations(id),
        partner_id      NVARCHAR(64)     NOT NULL CONSTRAINT FK_fFinance_conv_partner REFERENCES dbo.fFinance_partners(id),
        title           NVARCHAR(300)    NOT NULL CONSTRAINT DF_fFinance_conv_title DEFAULT N'New Consultation',
        status          NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_conv_status DEFAULT N'active'
                            CONSTRAINT CK_fFinance_conv_status CHECK (status IN (N'active', N'archived', N'deleted')),
        summary         NVARCHAR(MAX)    NULL,
        model_name      NVARCHAR(128)    NULL,
        retention_class NVARCHAR(32)     NOT NULL CONSTRAINT DF_fFinance_conv_ret DEFAULT N'standard',
        created_at      FLOAT            NOT NULL,
        last_active_at  FLOAT            NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_conv_partner_active' AND object_id = OBJECT_ID(N'dbo.fFinance_conversations'))
    CREATE INDEX IX_fFinance_conv_partner_active ON dbo.fFinance_conversations(partner_id, status, last_active_at DESC);
GO

IF OBJECT_ID(N'dbo.fFinance_messages', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_messages (
        id                  NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_messages PRIMARY KEY,
        conversation_id     NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_msg_conv REFERENCES dbo.fFinance_conversations(id) ON DELETE CASCADE,
        partner_id          NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_msg_partner REFERENCES dbo.fFinance_partners(id),
        role                NVARCHAR(16)  NOT NULL CONSTRAINT CK_fFinance_msg_role CHECK (role IN (N'user', N'assistant', N'system')),
        content             NVARCHAR(MAX) NOT NULL,
        citations_json      NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_msg_cit DEFAULT N'[]',
        tool_calls_json     NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_msg_tools DEFAULT N'[]',
        correlation_id      NVARCHAR(64)  NOT NULL,
        created_at          FLOAT         NOT NULL,
        thinking_text       NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_msg_think DEFAULT N'',
        visualizations_json NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_msg_viz DEFAULT N'[]'
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_msg_conv_time' AND object_id = OBJECT_ID(N'dbo.fFinance_messages'))
    CREATE INDEX IX_fFinance_msg_conv_time ON dbo.fFinance_messages(partner_id, conversation_id, created_at ASC);
GO

IF OBJECT_ID(N'dbo.fFinance_thread_attachments', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_thread_attachments (
        id              NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_thread_attachments PRIMARY KEY,
        conversation_id NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_att_conv REFERENCES dbo.fFinance_conversations(id) ON DELETE CASCADE,
        partner_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_att_partner REFERENCES dbo.fFinance_partners(id),
        filename        NVARCHAR(260) NOT NULL,
        mime_type       NVARCHAR(128) NOT NULL,
        scan_status     NVARCHAR(16)  NOT NULL CONSTRAINT DF_fFinance_att_scan DEFAULT N'quarantine'
                            CONSTRAINT CK_fFinance_att_scan CHECK (scan_status IN (N'quarantine', N'clean', N'rejected')),
        storage_ref     NVARCHAR(500) NULL,
        created_at      FLOAT         NOT NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_partner_memory_facts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_memory_facts (
        id            NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_partner_memory_facts PRIMARY KEY,
        partner_id    NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_pmf_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        subject       NVARCHAR(128) NOT NULL,
        attribute     NVARCHAR(128) NOT NULL,
        value         NVARCHAR(MAX) NOT NULL,
        confidence    FLOAT         NOT NULL,
        support       INT           NOT NULL CONSTRAINT DF_fFinance_pmf_sup DEFAULT 1,
        status        NVARCHAR(16)  NOT NULL CONSTRAINT DF_fFinance_pmf_status DEFAULT N'active'
                          CONSTRAINT CK_fFinance_pmf_status CHECK (status IN (N'active', N'superseded', N'deleted')),
        superseded_by NVARCHAR(64)  NULL,
        valid_from    FLOAT         NOT NULL,
        valid_to      FLOAT         NULL,
        source        NVARCHAR(64)  NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_pmf_lookup' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_memory_facts'))
    CREATE INDEX IX_fFinance_pmf_lookup ON dbo.fFinance_partner_memory_facts(partner_id, status, subject, attribute);
GO

IF OBJECT_ID(N'dbo.fFinance_partner_memory_items', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_memory_items (
        id             NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_partner_memory_items PRIMARY KEY,
        partner_id     NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_pmi_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        kind           NVARCHAR(16)  NOT NULL CONSTRAINT CK_fFinance_pmi_kind CHECK (kind IN (N'semantic', N'episodic', N'procedural')),
        text           NVARCHAR(MAX) NOT NULL,
        embedding_json NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_pmi_emb DEFAULT N'[]',
        importance     FLOAT         NOT NULL,
        confidence     FLOAT         NOT NULL,
        t              FLOAT         NOT NULL,
        status         NVARCHAR(16)  NOT NULL CONSTRAINT DF_fFinance_pmi_status DEFAULT N'active',
        meta_json      NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_pmi_meta DEFAULT N'{}'
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_pmi_partner' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_memory_items'))
    CREATE INDEX IX_fFinance_pmi_partner ON dbo.fFinance_partner_memory_items(partner_id, kind, status);
GO

IF OBJECT_ID(N'dbo.fFinance_partner_short_term_memory', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_short_term_memory (
        id              NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_partner_short_term_memory PRIMARY KEY,
        partner_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_pstm_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        conversation_id NVARCHAR(64)  NOT NULL,
        role            NVARCHAR(16)  NOT NULL,
        text            NVARCHAR(MAX) NOT NULL,
        t               FLOAT         NOT NULL,
        expires_at      FLOAT         NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_pstm_partner' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_short_term_memory'))
    CREATE INDEX IX_fFinance_pstm_partner ON dbo.fFinance_partner_short_term_memory(partner_id, conversation_id, t);
GO

IF OBJECT_ID(N'dbo.fFinance_partner_conversation_memory', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_conversation_memory (
        conversation_id NVARCHAR(64)  NOT NULL CONSTRAINT PK_fFinance_partner_conversation_memory PRIMARY KEY,
        partner_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_pcmem_partner REFERENCES dbo.fFinance_partners(id) ON DELETE CASCADE,
        title           NVARCHAR(400) NOT NULL CONSTRAINT DF_fFinance_pcmem_title DEFAULT N'',
        summary         NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_pcmem_sum DEFAULT N'',
        topics_json     NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_pcmem_top DEFAULT N'[]',
        decisions_json  NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_pcmem_dec DEFAULT N'[]',
        turns           INT           NOT NULL CONSTRAINT DF_fFinance_pcmem_turns DEFAULT 0,
        first_t         FLOAT         NOT NULL,
        last_t          FLOAT         NOT NULL,
        status          NVARCHAR(16)  NOT NULL CONSTRAINT DF_fFinance_pcmem_status DEFAULT N'active'
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_pcm_partner' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_conversation_memory'))
    CREATE INDEX IX_fFinance_pcm_partner ON dbo.fFinance_partner_conversation_memory(partner_id, status, last_t);
GO

IF OBJECT_ID(N'dbo.fFinance_knowledge_documents', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_knowledge_documents (
        id                NVARCHAR(64)     NOT NULL CONSTRAINT PK_fFinance_knowledge_documents PRIMARY KEY,
        organization_id   UNIQUEIDENTIFIER NULL     CONSTRAINT FK_fFinance_kb_org REFERENCES tenancy.organizations(id),
        doc_key           NVARCHAR(128)    NOT NULL,
        title             NVARCHAR(300)    NOT NULL,
        doc_type          NVARCHAR(32)     NOT NULL CONSTRAINT CK_fFinance_kdoc_type CHECK (doc_type IN (N'product', N'operational', N'compliance', N'research')),
        source_authority  NVARCHAR(64)     NOT NULL,
        approval_status   NVARCHAR(16)     NOT NULL CONSTRAINT DF_fFinance_kdoc_status DEFAULT N'pending'
                              CONSTRAINT CK_fFinance_kdoc_status CHECK (approval_status IN (N'pending', N'processing', N'approved', N'failed', N'retired')),
        version           NVARCHAR(32)     NOT NULL,
        product_tags_json NVARCHAR(MAX)    NOT NULL CONSTRAINT DF_fFinance_kdoc_tags DEFAULT N'[]',
        segment_scope     NVARCHAR(64)     NOT NULL CONSTRAINT DF_fFinance_kdoc_scope DEFAULT N'all_partners',
        language          NVARCHAR(8)      NOT NULL CONSTRAINT DF_fFinance_kdoc_lang DEFAULT N'en',
        valid_from        NVARCHAR(16)     NULL,
        valid_to          NVARCHAR(16)     NULL,
        checksum          NVARCHAR(128)    NOT NULL,
        vault_path        NVARCHAR(500)    NOT NULL,
        error_message     NVARCHAR(MAX)    NULL,
        created_at        FLOAT            NOT NULL,
        owner_partner_id  NVARCHAR(64)     NULL,
        visibility        NVARCHAR(24)     NOT NULL CONSTRAINT DF_fFinance_kdoc_vis DEFAULT N'shared',
        CONSTRAINT UQ_fFinance_kdoc_key_ver UNIQUE (doc_key, version)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_kdoc_acl' AND object_id = OBJECT_ID(N'dbo.fFinance_knowledge_documents'))
    CREATE INDEX IX_fFinance_kdoc_acl ON dbo.fFinance_knowledge_documents(approval_status, valid_to, doc_type);
GO

IF OBJECT_ID(N'dbo.fFinance_knowledge_chunks', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_knowledge_chunks (
        id              NVARCHAR(128) NOT NULL CONSTRAINT PK_fFinance_knowledge_chunks PRIMARY KEY,
        document_id     NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_kbc_doc REFERENCES dbo.fFinance_knowledge_documents(id) ON DELETE CASCADE,
        chunk_index     INT           NOT NULL,
        page_number     INT           NOT NULL CONSTRAINT DF_fFinance_kbc_page DEFAULT 1,
        section_heading NVARCHAR(300) NOT NULL CONSTRAINT DF_fFinance_kbc_sec DEFAULT N'',
        content         NVARCHAR(MAX) NOT NULL,
        token_count     INT           NOT NULL,
        embedding_dim   INT           NOT NULL,
        embedding_json  NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_kbc_emb DEFAULT N'[]',
        metadata_json   NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_kbc_meta DEFAULT N'{}',
        CONSTRAINT UQ_fFinance_kchunk_doc_idx UNIQUE (document_id, chunk_index)
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_knowledge_assets', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_knowledge_assets (
        id           NVARCHAR(128) NOT NULL CONSTRAINT PK_fFinance_knowledge_assets PRIMARY KEY,
        document_id  NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_kba_doc REFERENCES dbo.fFinance_knowledge_documents(id) ON DELETE CASCADE,
        file_name    NVARCHAR(260) NOT NULL,
        rel_path     NVARCHAR(500) NOT NULL,
        page_number  INT           NOT NULL CONSTRAINT DF_fFinance_kba_page DEFAULT 1,
        width        INT           NOT NULL CONSTRAINT DF_fFinance_kba_w DEFAULT 0,
        height       INT           NOT NULL CONSTRAINT DF_fFinance_kba_h DEFAULT 0,
        sha256       NVARCHAR(80)  NOT NULL CONSTRAINT DF_fFinance_kba_sha DEFAULT N'',
        created_at   FLOAT         NOT NULL
    );
END;
GO

IF OBJECT_ID(N'dbo.fFinance_partner_preferences', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_partner_preferences (
        id           NVARCHAR(96)  NOT NULL CONSTRAINT PK_fFinance_partner_prefs PRIMARY KEY,
        partner_id   NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_prefs_partner REFERENCES dbo.fFinance_partners(id),
        pref_key     NVARCHAR(120) NOT NULL,
        pref_value   NVARCHAR(500) NOT NULL,
        source       NVARCHAR(40)  NOT NULL CONSTRAINT DF_fFinance_prefs_src DEFAULT N'chat',
        confidence   FLOAT         NOT NULL CONSTRAINT DF_fFinance_prefs_conf DEFAULT 0.85,
        support      INT           NOT NULL CONSTRAINT DF_fFinance_prefs_sup DEFAULT 1,
        evidence     NVARCHAR(500) NOT NULL CONSTRAINT DF_fFinance_prefs_ev DEFAULT N'',
        created_at   FLOAT         NOT NULL,
        updated_at   FLOAT         NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_prefs_partner' AND object_id = OBJECT_ID(N'dbo.fFinance_partner_preferences'))
    CREATE INDEX IX_fFinance_prefs_partner ON dbo.fFinance_partner_preferences(partner_id, pref_key);
GO

IF OBJECT_ID(N'dbo.fFinance_hitl_history', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.fFinance_hitl_history (
        id              NVARCHAR(96)  NOT NULL CONSTRAINT PK_fFinance_hitl_hist PRIMARY KEY,
        partner_id      NVARCHAR(64)  NOT NULL CONSTRAINT FK_fFinance_hitl_partner REFERENCES dbo.fFinance_partners(id),
        conversation_id NVARCHAR(64)  NOT NULL CONSTRAINT DF_fFinance_hitl_conv DEFAULT N'',
        kind            NVARCHAR(32)  NOT NULL CONSTRAINT DF_fFinance_hitl_kind DEFAULT N'question',
        mode            NVARCHAR(32)  NOT NULL CONSTRAINT DF_fFinance_hitl_mode DEFAULT N'input',
        question        NVARCHAR(MAX) NOT NULL,
        options_json    NVARCHAR(MAX) NOT NULL CONSTRAINT DF_fFinance_hitl_opts DEFAULT N'[]',
        answer          NVARCHAR(MAX) NOT NULL,
        preference_key  NVARCHAR(120) NOT NULL CONSTRAINT DF_fFinance_hitl_pkey DEFAULT N'',
        created_at      FLOAT         NOT NULL
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_fFinance_hitl_partner' AND object_id = OBJECT_ID(N'dbo.fFinance_hitl_history'))
    CREATE INDEX IX_fFinance_hitl_partner ON dbo.fFinance_hitl_history(partner_id, conversation_id, created_at DESC);
GO
