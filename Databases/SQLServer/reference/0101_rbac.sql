-- RBAC reference data: permission definitions and the three system roles.
-- Idempotent (MERGE); safe to run on every setup. Contains no users or company data.

MERGE iam.permissions AS t
USING (VALUES
    -- Platform scope: the product owner
    ('platform.organizations.read',   'platform', 'companies',    N'View companies, their subscriptions and usage'),
    ('platform.organizations.manage', 'platform', 'companies',    N'Suspend or reactivate companies and change their billing mode'),
    ('platform.catalog.manage',       'platform', 'catalog',      N'Create and price products, plans, seat tiers and credit packs'),
    ('platform.capabilities.manage',  'platform', 'governance',   N'Register tools and MCP servers and grant them to companies'),
    ('platform.credits.grant',        'platform', 'billing',      N'Grant credits to companies on owner-managed billing'),
    ('platform.billing.read',         'platform', 'billing',      N'View revenue, invoices and payments across companies'),
    ('platform.audit.read',           'platform', 'audit',        N'Read the platform audit log'),
    -- Organization scope: company admins and members
    ('org.users.read',                'organization', 'people',   N'View users in the company'),
    ('org.users.manage',              'organization', 'people',   N'Create, suspend and assign roles to users'),
    ('org.roles.manage',              'organization', 'people',   N'Create roles and choose their permissions and tools'),
    ('org.billing.read',              'organization', 'billing',  N'View subscriptions, invoices and the credit wallet'),
    ('org.billing.manage',            'organization', 'billing',  N'Buy products and seats, and buy credit packs'),
    ('org.credits.allocate',          'organization', 'billing',  N'Allocate and reclaim credits for users'),
    ('org.usage.read',                'organization', 'insight',  N'View the billometer and usage of every user'),
    ('org.reports.users',             'organization', 'insight',  N'Generate per-user reports and ask questions about user activity'),
    ('org.knowledge.manage',          'organization', 'knowledge', N'Upload documents and decide what enters the knowledge base'),
    ('org.ingestion.manage',          'organization', 'knowledge', N'Run structured and unstructured data ingestion'),
    ('org.capabilities.manage',       'organization', 'governance', N'Request tools and MCP servers and assign them to roles'),
    ('org.skills.manage',             'organization', 'governance', N'Install skills for roles'),
    ('org.datasources.manage',        'organization', 'governance', N'Configure database connections for the agent'),
    ('org.audit.read',                'organization', 'audit',    N'Read the company audit log'),
    ('agent.chat',                    'organization', 'workspace', N'Chat with the agent using the tools and knowledge the role allows'),
    ('knowledge.read',                'organization', 'workspace', N'Search and read the knowledge the role allows'),
    ('analytics.use',                 'organization', 'workspace', N'Generate analytics, visualizations and dynamic dashboards'),
    ('reports.generate',              'organization', 'workspace', N'Generate reports and diagrams'),
    ('exports.download',              'organization', 'workspace', N'Download reports, audio notes and Excel files'),
    ('voice.use',                     'organization', 'workspace', N'Talk to the agent (speech to text and text to speech)'),
    ('memory.self',                   'organization', 'workspace', N'Manage own memories and dreaming')
) AS s (permission_key, scope, category, description)
ON t.permission_key = s.permission_key
WHEN MATCHED THEN UPDATE SET scope = s.scope, category = s.category, description = s.description
WHEN NOT MATCHED THEN INSERT (permission_key, scope, category, description) VALUES (s.permission_key, s.scope, s.category, s.description);
GO

MERGE iam.roles AS t
USING (VALUES
    ('platform_owner', N'Product owner', N'Super admin of the FinKosh platform. Manages companies, catalog and grants.', 'platform'),
    ('company_admin',  N'Company admin', N'Manages the company''s users, roles, knowledge, tools and spend.',           'organization'),
    ('member',         N'Member',        N'Default role for company users: chat, analytics, reports and voice.',        'organization')
) AS s (role_key, name, description, scope)
ON t.organization_id IS NULL AND t.role_key = s.role_key
WHEN MATCHED THEN UPDATE SET name = s.name, description = s.description, scope = s.scope
WHEN NOT MATCHED THEN INSERT (role_key, name, description, scope, is_system, organization_id)
                      VALUES (s.role_key, s.name, s.description, s.scope, 1, NULL);
GO

-- System role permissions are owned by this file: rebuild them each run.
DELETE rp FROM iam.role_permissions rp JOIN iam.roles r ON r.id = rp.role_id WHERE r.is_system = 1;
GO
INSERT INTO iam.role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM iam.roles r
JOIN iam.permissions p ON
    (r.role_key = 'platform_owner' AND p.scope = 'platform')
    OR (r.role_key = 'company_admin' AND p.scope = 'organization')
    OR (r.role_key = 'member' AND p.permission_key IN (
        'agent.chat', 'knowledge.read', 'analytics.use', 'reports.generate', 'exports.download', 'voice.use', 'memory.self'))
WHERE r.is_system = 1;
GO
