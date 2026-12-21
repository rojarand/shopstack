# Project Customisations

**Status:** Development workspace, change detection and capture (M6 baseline).

Shopstack keeps project-specific changes as deltas from the upstream application rather than a full fork. A per-project customisation repository stores only new files, patches to upstream files and deletion records.

## Development workspace

`shopstack workspace` retrieves the pinned upstream archive selected by the lock, verifies its checksum, and extracts it into a workspace directory containing:

- the writable working copy;
- a pristine `.shopstack-baseline/` snapshot;
- a `.shopstack-baseline.json` manifest recording the application version, checksum and a SHA-256 for every upstream file.

The workspace is created by the Docker-based Shopstack runtime. To edit inside a container, mount the workspace into the locked application runtime image:

```sh
docker run --rm -it -v "$(pwd)/workspace:/var/www/html" \
  shopstack-app-example-org-example-shop:8.2.0 sh
```

## Detecting changes

`shopstack changes` compares the working copy against the baseline manifest and reports added, modified, deleted and renamed files:

```sh
docker compose run --rm dev shopstack changes --workspace-dir workspace
```

## Capturing changes

`shopstack capture` runs a hybrid review workflow:

1. detect changes;
2. suggest a classification for each;
3. exclude runtime data, caches, uploads and secrets;
4. require explicit approval (`--approve`, or an interactive prompt);
5. write approved deltas into the customisation repository;
6. show the Git status for review and commit.

```sh
docker compose run --rm dev shopstack capture \
  --workspace-dir workspace \
  --customisation-dir customisation \
  --approve
```

Capture never commits automatically.

## Customisation repository layout

```text
customisation/
  customisation.json   # metadata: baseline version/checksum, files, patches, deletions, renames
  files/               # new project-owned files (full content)
  patches/             # unified diffs for modified upstream files
```

Modifications to upstream files are stored as ordered unified patches; deletions are recorded by path. Renamed files are recorded as a rename plus the new file content.

## Default exclusions

By default these paths are excluded from capture because they are runtime data, caches, uploads, generated or secret material:

- `var/`, `cache/`, `logs/`, `*.log`
- `img/`, `download/`, `upload/`
- `config/settings.inc.php`, `app/config/parameters.php`
- `.env`, `*.env`, `.git/`

Excluded changes are shown in the proposal but never written to the customisation repository.

## Patch metadata and ordering

`customisation.json` records each patch with its source file path, SHA-256 checksum and a deterministic application order, together with the upstream baseline version/checksum the patches were made against and the customisation source revision.

## Patch reconciliation

When the upstream baseline changes, `shopstack reconcile` applies each patch to the new baseline:

1. if the patch context still matches, it is applied directly;
2. otherwise a line-based three-way merge (base, ours, theirs) combines the customisation with the upstream change;
3. overlapping changes that differ are reported as conflicts.

```sh
docker compose run --rm dev shopstack reconcile \
  --customisation-dir customisation \
  --old-baseline-dir old-baseline \
  --new-baseline-dir new-baseline
```

Clean patches are merged into the new baseline. Conflicts are reported with their base/ours/theirs lines and the command exits non-zero. `shopstack build --customisation-dir` applies the customisation repository to the artifact and fails if any patch conflicts, so unresolved conflicts can never be silently dropped or accepted.
