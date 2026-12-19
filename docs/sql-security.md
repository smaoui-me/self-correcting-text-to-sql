# SQL execution security boundary

Model output is untrusted input. The execution boundary therefore delegates authorization to SQLite and applies independent resource limits before returning rows. It does not decide safety by checking whether text begins with `SELECT`; comments, common table expressions, and compound statements make that approach incomplete.

## Controls

| Control | Enforcement layer | Why it exists |
| --- | --- | --- |
| URI connection with `mode=ro` | SQLite / operating system | Prevents the connection from writing the database file or creating a missing database. |
| `PRAGMA query_only=ON` | SQLite | Rejects data and schema changes even if a connection mode is changed accidentally. |
| Authorizer allowlist | SQLite virtual machine | Permits only read, select, function, and recursive-query opcodes. It rejects writes, schema changes, transactions, pragmas, attachment, and other operations after SQLite parses the statement. |
| Extension loading disabled and dangerous file/extension functions denied | SQLite plus application policy | Prevents model SQL from loading native code or using common SQLite shell file functions. |
| `SQLITE_DBCONFIG_DEFENSIVE` when supported | SQLite | Adds engine-level protection against features that can corrupt database files or bypass normal invariants. |
| Attachment limit of zero | SQLite | Prevents access to another database file even if attachment authorization regresses. |
| Single `connection.execute` call | Python SQLite API | Rejects multiple statements rather than executing a trailing statement. |
| SQL, value, and column limits | SQLite plus an early application check | Bounds parser input, unusually large cells, and very wide results before they consume unbounded memory. |
| Cooperative progress deadline | SQLite virtual machine | Interrupts long recursive queries, scans, joins, and expressions. |
| Row and aggregate result-byte limits | Application | Prevents excessive results from being retained in graph state, reports, and model prompts. Exceeding a limit is an error; results are never silently truncated. |
| Sanitized SQLite errors | Agent node | Gives the repair model useful parser or schema feedback without stack traces, source paths, or Python internals. |

The default limits are 20,000 SQL characters, 100 columns, 256,000 bytes for a SQLite value or row, 1,000 returned rows, approximately 1,000,000 bytes of returned cell data, and two seconds of SQLite virtual-machine time. Callers can construct `Database` with smaller limits for a stricter environment.

## Scope and residual risk

Read-only mode, the authorizer, attachment limits, and extension controls are database-enforced restrictions. Length checks, result accounting, and error sanitization are application controls. They provide defense in depth rather than replacing the database restrictions.

The timeout is cooperative: SQLite checks it every 1,000 virtual-machine operations. It is not process isolation and cannot guarantee a hard CPU or memory ceiling for every native SQLite operation. The aggregate byte limit is computed from encoded returned values after SQLite materializes each row, so the single-value limit remains necessary. Container CPU and memory limits provide an outer boundary for the CLI deployment.

These controls protect a single read-only database. They do not implement table-, column-, row-, or user-level authorization. Schema text, questions, repair errors, and result previews are still sent to the configured model provider.

## Regression coverage

Offline tests permit joins, aggregates, subqueries, CTEs, recursive CTEs, window functions, compound selects, ordering, and scalar expressions. They reject data changes, DDL, transactions, pragmas, database attachment, extension loading, file functions, malformed SQL, and multiple statements. Separate tests exercise every resource limit and verify that agent state contains a sanitized repair error.
