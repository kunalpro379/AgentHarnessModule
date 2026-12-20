-- Cleanup any stray legacy unprefixed dbo tables created before the unified f<Usecase>_* design.
-- Safe and idempotent: only drops unprefixed dbo legacy tables if they still exist in FinKosh.

DROP TABLE IF EXISTS dbo.Banking_Details;
GO

DROP TABLE IF EXISTS dbo.Banking_Income_Details;
GO

DROP TABLE IF EXISTS dbo.Banking_Income_Details_crs;
GO
