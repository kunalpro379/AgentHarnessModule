-- FinKosh: schemas. Each concern lives in its own schema so permissions can be granted per area.
--   meta        migration bookkeeping
--   iam         users, roles, permissions, sessions
--   tenancy     companies (organizations) and their members
--   catalog     products, features, plans and pricing (managed by the product owner)
--   billing     subscriptions, seats, invoices, payments, credits, usage
--   governance  tool / MCP / internet / privacy capabilities and who may use them
--   audit       append-only security and admin events

IF SCHEMA_ID('iam') IS NULL EXEC('CREATE SCHEMA iam');
GO
IF SCHEMA_ID('tenancy') IS NULL EXEC('CREATE SCHEMA tenancy');
GO
IF SCHEMA_ID('catalog') IS NULL EXEC('CREATE SCHEMA catalog');
GO
IF SCHEMA_ID('billing') IS NULL EXEC('CREATE SCHEMA billing');
GO
IF SCHEMA_ID('governance') IS NULL EXEC('CREATE SCHEMA governance');
GO
IF SCHEMA_ID('audit') IS NULL EXEC('CREATE SCHEMA audit');
GO
