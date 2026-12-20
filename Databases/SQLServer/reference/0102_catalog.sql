-- Catalog reference data: the feature list and the products built on the harness.
-- Plans and prices are NOT defined here: the product owner sets them in the owner console.
-- Idempotent (MERGE); safe to run on every setup.

MERGE catalog.features AS t
USING (VALUES
    -- Company admin features
    ('knowledge_base',      N'Knowledge base management',     N'Upload documents and decide what is stored in the knowledge base.',                                   'admin',  'knowledge',  10),
    ('data_ingestion',      N'Structured and unstructured ingestion', N'Separate tables from prose, render each in its own format and give the agent clean context.',   'admin',  'knowledge',  20),
    ('tool_access',         N'Tool and MCP access control',   N'Choose which tools, MCP servers and internet access each role gets.',                                  'admin',  'governance', 30),
    ('database_setup',      N'Database connections',          N'Connect company databases the agent can query.',                                                      'admin',  'governance', 40),
    ('billometer',          N'Billometer and usage tracking', N'Track usage and spend for every user and generate per-user reports.',                                 'admin',  'insight',    50),
    ('knowledge_dreaming',  N'Knowledge dreaming',            N'Summarize and consolidate all conversations, and ask questions about users'' data.',                  'admin',  'insight',    60),
    ('skills_rbac',         N'Skills and role-based access',  N'Install skills and decide which roles get which tools and knowledge.',                                'admin',  'governance', 70),
    -- Member features
    ('agent_chat',          N'Agent chat',                    N'Chat with the agent using the tools and knowledge the admin allowed.',                                'member', 'workspace', 110),
    ('history_analytics',   N'Consolidated history',          N'See consolidated, summarized data and past analytics.',                                               'member', 'workspace', 120),
    ('analytics_viz',       N'Analytics and visualization',   N'Generate analytics and visualizations from the knowledge you can access.',                            'member', 'workspace', 130),
    ('voice_agent',         N'Voice conversations',           N'Talk to the agent by voice.',                                                                         'member', 'workspace', 140),
    ('memory_dreaming',     N'Personal memory and dreaming',  N'Manage your own memories and dreaming.',                                                              'member', 'workspace', 150),
    ('dynamic_dashboards',  N'Dynamic dashboards',            N'Query classification and dashboards with suggestions, predictions and recommendations.',             'member', 'workspace', 160),
    ('reports_diagrams',    N'Reports and diagrams',          N'Generate reports and diagrams.',                                                                      'member', 'workspace', 170),
    ('multi_format_output', N'Report, audio and Excel output', N'Receive answers as reports, audio notes or Excel files.',                                            'member', 'workspace', 180),
    ('speech_services',     N'Speech to text and text to speech', N'Integrated speech recognition and voice output.',                                                 'member', 'workspace', 190),
    ('call_audit',          N'Collection call audits',        N'Upload call recordings; get transcripts, sentiment, payment risk (RED/AMBER/GREEN) and next steps.',  'member', 'workspace', 200)
) AS s (feature_key, name, description, audience, category, sort_order)
ON t.feature_key = s.feature_key
WHEN MATCHED THEN UPDATE SET name = s.name, description = s.description, audience = s.audience, category = s.category, sort_order = s.sort_order
WHEN NOT MATCHED THEN INSERT (feature_key, name, description, audience, category, sort_order)
                      VALUES (s.feature_key, s.name, s.description, s.audience, s.category, s.sort_order);
GO

-- Products are inserted once; the owner edits names, copy and status in the console afterwards.
MERGE catalog.products AS t
USING (VALUES
    ('finance',      N'FinKosh Finance',  N'The finance agent for advisory and wealth teams.', N'Grounded analytics, dashboards, reports and knowledge for finance teams, with tools and data access set per role.', 'active', 10),
    ('voice_agents', N'FinKosh Voice',    N'Voice agents that talk to your customers and staff.', N'Speech to text, text to speech and voice conversations on top of the same governed agent.',                      'active', 20),
    ('credit_gpt',   N'FinKosh Credit',   N'Credit assessment and enquiry workflows.',           N'Document ingestion, credit assessment workflows and reports for lending teams.',                               'active', 30)
) AS s (product_key, name, tagline, description, status, sort_order)
ON t.product_key = s.product_key
WHEN NOT MATCHED THEN INSERT (product_key, name, tagline, description, status, sort_order)
                      VALUES (s.product_key, s.name, s.tagline, s.description, s.status, s.sort_order);
GO

-- Which features each product can offer (plans pick from these).
INSERT INTO catalog.product_features (product_id, feature_key)
SELECT p.id, f.feature_key
FROM catalog.products p
JOIN catalog.features f ON
    p.product_key = 'finance'
    OR (p.product_key = 'voice_agents' AND f.feature_key IN (
        'tool_access', 'billometer', 'skills_rbac', 'agent_chat', 'voice_agent', 'memory_dreaming',
        'reports_diagrams', 'multi_format_output', 'speech_services', 'knowledge_base'))
    OR (p.product_key = 'credit_gpt' AND f.feature_key IN (
        'knowledge_base', 'data_ingestion', 'tool_access', 'database_setup', 'billometer', 'skills_rbac',
        'agent_chat', 'history_analytics', 'analytics_viz', 'reports_diagrams', 'multi_format_output'))
WHERE NOT EXISTS (SELECT 1 FROM catalog.product_features x WHERE x.product_id = p.id AND x.feature_key = f.feature_key);
GO
