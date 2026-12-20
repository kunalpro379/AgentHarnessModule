-- Permissions for the application stage and for reviewing applications.

MERGE iam.permissions AS t
USING (VALUES
    ('org.application.read',          'organization', 'onboarding', N'View the company''s application and its review status'),
    ('platform.applications.review',  'platform',     'companies',  N'Approve or reject company applications'),
    ('platform.access.manage',        'platform',     'companies',  N'Give, change or remove a company''s product access and seats'),
    ('self.sessions.manage',          'organization', 'workspace',  N'See and end own sign-in sessions')
) AS s (permission_key, scope, category, description)
ON t.permission_key = s.permission_key
WHEN MATCHED THEN UPDATE SET scope = s.scope, category = s.category, description = s.description
WHEN NOT MATCHED THEN INSERT (permission_key, scope, category, description) VALUES (s.permission_key, s.scope, s.category, s.description);
GO

INSERT INTO iam.role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM iam.roles r
JOIN iam.permissions p ON
    (r.role_key = 'platform_owner' AND p.permission_key IN ('platform.applications.review', 'platform.access.manage'))
    OR (r.role_key = 'company_admin' AND p.permission_key IN ('org.application.read', 'self.sessions.manage'))
    OR (r.role_key = 'member' AND p.permission_key = 'self.sessions.manage')
WHERE r.is_system = 1
  AND NOT EXISTS (SELECT 1 FROM iam.role_permissions x WHERE x.role_id = r.id AND x.permission_key = p.permission_key);
GO
