# Shopstack

Shopstack is a declarative, reproducible infrastructure and application deployment framework. It is intended to support multiple independently configured projects, initially focusing on e-commerce applications such as PrestaShop, with room for WooCommerce, Magento and other application types.

Documentation is organised around a single source of truth per topic. This README is the entry point and map; it does not duplicate procedures, commands or design principles. The ownership rules are defined in [Documentation specification and map](DOCUMENTATION.md).

## Where to look

| I want to... | Read |
|--------------|------|
| Understand the project scope and documentation map | This README and [DOCUMENTATION.md](DOCUMENTATION.md) |
| Read the normative requirements | [SPECIFICATION.md](SPECIFICATION.md) |
| Understand the enduring system architecture | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Bootstrap a host, use the interactive menu or create a new shop | [OPERATIONS.md](OPERATIONS.md), starting with [Bootstrap](OPERATIONS.md#1-bootstrap), [Interactive menu](OPERATIONS.md#interactive-menu) and [New shop runbook](OPERATIONS.md#2-new-shop-runbook) |
| Define organisation, project and secret configuration | [CONFIGURATION.md](CONFIGURATION.md) |
| Understand compatibility metadata, version policies, locks and restore mode | [VERSIONING.md](VERSIONING.md) |
| Understand Compose rendering, planning, apply, state, status, verification and host ingress | [INFRASTRUCTURE.md](INFRASTRUCTURE.md) |
| Understand PrestaShop artifact builds, runtime behaviour, persistent data and health checks | [APPLICATION.md](APPLICATION.md) |
| Work with customisation workspaces, capture and patch reconciliation | [CUSTOMISATION.md](CUSTOMISATION.md) |
| Issue, renew, deploy or schedule TLS certificates | [TLS.md](TLS.md) |
| Configure or operate backups and restores | [BACKUP.md](BACKUP.md) |
| Check release, schema compatibility and supported environment policy | [RELEASE.md](RELEASE.md) |
| Develop, test, lint or type-check Shopstack | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Read architecture decision records | [DECISIONS.md](DECISIONS.md) |
| Review delivery history and evidence | [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) |
| Follow rules for coding agents | [AGENTS.md](AGENTS.md) |

## Status

Documentation describes the intended system. Delivery evidence and historical progress are recorded in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); release policy is in [RELEASE.md](RELEASE.md).
