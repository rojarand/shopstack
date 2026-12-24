# Documentation Specification and Map

**Status:** Active documentation policy.

This document is the single source of truth for where documentation content belongs. Its purpose is to prevent the same instruction, command, schema detail or explanation from being maintained in multiple files.

## Canonical ownership

Every topic has exactly one canonical document. Other documents link to it instead of repeating its content.

| Topic | Canonical document | Contains |
|-------|--------------------|----------|
| Entry point and documentation map | `README.md` | Overview and links to canonical documents only. No procedures or command syntax. |
| Documentation policy | `DOCUMENTATION.md` | Ownership map and single-source-of-truth rules. |
| Normative requirements | `SPECIFICATION.md` | MUST/SHOULD requirements. No implementation steps, command syntax or operational runbooks. |
| System structure | `ARCHITECTURE.md` | Enduring architecture, component boundaries and design principles. Links to operational procedures instead of reproducing them. |
| Configuration schema | `CONFIGURATION.md` | File layout, precedence, schema fields, secret-file rules and validation command reference. |
| Versioning and locks | `VERSIONING.md` | Compatibility catalog, resolution rules, lock schema, restore-mode validation and `resolve` command reference. |
| Infrastructure and ingress | `INFRASTRUCTURE.md` | Compose rendering, planning, state, status, verification, apply/plan command reference and host nginx synchronization mechanics. |
| Application integration | `APPLICATION.md` | PrestaShop artifact build, runtime image, entrypoint behaviour, persistent paths, provenance and health probes. |
| Customisations | `CUSTOMISATION.md` | Workspace, change detection, capture, exclusions, patch metadata and reconciliation. |
| TLS | `TLS.md` | Certificate lifecycle, challenge types and paths, certificate command reference and renewal schedule installation. |
| Backup and restore | `BACKUP.md` | Backup destinations, backup set and live data collection, scheduled backups, backup/restore command reference and restore behaviour. |
| Operations | `OPERATIONS.md` | Host bootstrap procedure, interactive menu usage and new-shop runbook, plus operator checklists that are not subsystem reference material. |
| Release policy | `RELEASE.md` | Versioning policy, schema compatibility, supported environment and release process. |
| Development workflow | `CONTRIBUTING.md` | Host prerequisites pointer, repository layout, dependency policy, development commands and quality gates. |
| Decisions | `DECISIONS.md` | Architecture decision records and rationale. Historical decisions may mention superseded details without becoming current guidance. |
| Delivery history | `IMPLEMENTATION_PLAN.md` | Milestone delivery history and evidence. Not architecture or operator guidance. |
| Agent rules | `AGENTS.md` | Rules for contributors and coding agents. |

## Single-source-of-truth rules

1. **One canonical home per fact or instruction.** Put procedures, commands, schemas and explanations in their owning document. Other documents link to the canonical heading.
2. **README is an index.** It may summarise the project purpose and link to documents, but it must not contain bootstrap steps, new-shop commands, design-principle lists or other duplicated reference content.
3. **SPECIFICATION is normative only.** It states required behaviour. Concrete command syntax, file paths and step-by-step procedures belong in the owning subsystem or operations document.
4. **OPERATIONS owns operational sequences.** Bootstrap and new-shop runbooks live in `OPERATIONS.md`. They reference subsystem command sections rather than reproducing command blocks already documented elsewhere.
5. **Subsystem documents own their command reference.** Validation commands belong in `CONFIGURATION.md`, lock commands in `VERSIONING.md`, lifecycle commands in `INFRASTRUCTURE.md`, application build commands in `APPLICATION.md`, TLS commands in `TLS.md` and backup/restore commands in `BACKUP.md`.
6. **ARCHITECTURE and DECISIONS explain why, not how to operate.** They may summarise component responsibilities and link to the owning document for current procedures.
7. **IMPLEMENTATION_PLAN records history.** Historical entries are not updated into current guidance; current guidance belongs in the canonical topic document.
8. **No copied command blocks.** If a command appears in an operations sequence and a subsystem reference, keep the executable block in one place and link to it from the other. Short inline command names are acceptable when they do not repeat flags or syntax.
9. **No duplicated explanatory paragraphs.** When the same explanation is needed in two places, state it once in the owning document and cross-reference it elsewhere.
10. **Changes update the owner and links.** When a procedure or schema changes, update its canonical document first, then search for links or stale repetitions and replace them with references.

## Review checklist

Before adding or editing documentation:

- Identify the topic owner from the table above.
- Put the fact, command or explanation only in that document.
- Replace repetition elsewhere with a link to the canonical heading.
- Check that `README.md` remains a map rather than a procedure.
- Check that `SPECIFICATION.md` remains normative rather than instructional.
- Search for copied command lines and repeated example values before committing.
