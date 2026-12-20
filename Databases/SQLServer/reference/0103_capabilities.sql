-- Capabilities the product owner can grant to a company: harness tools, internet access,
-- privacy controls and model access. MCP servers are registered from the owner console.
-- Idempotent (MERGE); safe to run on every setup.

MERGE governance.capabilities AS t
USING (VALUES
    ('tool.retrieve_knowledge', 'tool',     N'Knowledge retrieval',     N'Search the company knowledge base with citations.',                    'read'),
    ('tool.read_document',      'tool',     N'Document reader',         N'Read rendered documents and their tables.',                            'read'),
    ('tool.run_sql',            'tool',     N'Read-only SQL',           N'Query the company''s connected data with read-only SQL.',              'read'),
    ('tool.autoviz',            'tool',     N'Visualization (autoviz)', N'Charts, KPI strips and dashboards from any query result.',             'read'),
    ('tool.reports',            'tool',     N'Report generator',        N'Reports, decks and diagrams from the conversation and data.',          'read'),
    ('tool.exports',            'tool',     N'File exports',            N'Excel, PDF and audio note outputs.',                                   'write'),
    ('tool.memory',             'tool',     N'Memory',                  N'Remember and recall user preferences and facts.',                      'write'),
    ('tool.voice',              'tool',     N'Voice',                   N'Speech to text and text to speech.',                                   'external'),
    ('internet.web_search',     'internet', N'Web search',              N'Search the public web.',                                               'external'),
    ('internet.fetch_url',      'internet', N'Fetch web pages',         N'Read a public web page by URL.',                                       'external'),
    ('internet.browser',        'internet', N'Web browser (agent-browser)', N'Open public websites in a headless browser, read them and click or fill forms.', 'external'),
    ('privacy.pii_redaction',   'privacy',  N'PII redaction',           N'Mask personal data before it reaches a model.',                        'sensitive'),
    ('privacy.zero_retention',  'privacy',  N'Zero retention',          N'Do not keep conversation content after the session.',                  'sensitive'),
    ('model.external_llm',      'model',    N'External model access',   N'Allow prompts to be sent to an external model provider.',              'external')
) AS s (capability_key, kind, name, description, risk)
ON t.capability_key = s.capability_key
WHEN MATCHED THEN UPDATE SET kind = s.kind, name = s.name, description = s.description, risk = s.risk
WHEN NOT MATCHED THEN INSERT (capability_key, kind, name, description, risk) VALUES (s.capability_key, s.kind, s.name, s.description, s.risk);
GO

INSERT INTO governance.capabilities (capability_key, kind, name, description, risk, status)
SELECT v.capability_key, v.kind, v.name, v.description, v.risk, v.status
FROM (VALUES
    ('tool.email', 'tool', 'Email drafting & sending', 'Compose .eml drafts and send approved deliverables via SMTP or MS Graph.', 'external', 'active'),
    ('tool.excel_automation', 'tool', 'Excel workbook automation', 'Inspect, inject formulas, sort, chart, validate, and repair Excel workbooks.', 'write', 'active'),
    ('tool.credit_gpt', 'tool', 'CreditGPT underwriting', 'Run credit underwriting graphs, query credit bureau/banking data, and inspect DMS records.', 'read', 'active'),
    ('tool.superset', 'tool', 'Apache Superset BI', 'Query, pivot, compare and drill Superset datasets, read-only SQL Lab, and build Superset charts and dashboards.', 'read', 'active'),
    ('tool.hindsighting', 'tool', 'Credit Hindsighting', 'Post-disbursal loan audit: LOS/LMS/DMS case intake, document extraction, VKYC checks, rule engine and discrepancies.', 'read', 'active'),
    ('internet.browser', 'internet', 'Headless browser navigation', 'Browse interactive public webpages cleanly inside the sandbox.', 'external', 'active'),
    ('mcp_server.finkosh_excel', 'mcp_server', 'FinKosh Excel MCP', 'Formula-aware spreadsheet creation and live workbook automation MCP server.', 'write', 'active'),
    ('mcp_server.paperjsx', 'mcp_server', 'PaperJSX Document MCP', 'Generate PPTX decks, DOCX reports/contracts/invoices, and PDF reports via @paperjsx/mcp-server.', 'write', 'active'),
    ('mcp_server.viz', 'mcp_server', 'AntV Chart MCP', 'Advanced chart generation via @antv/mcp-server-chart.', 'read', 'active')
) AS v(capability_key, kind, name, description, risk, status)
WHERE NOT EXISTS (
    SELECT 1 FROM governance.capabilities g WHERE g.capability_key = v.capability_key
);
GO
