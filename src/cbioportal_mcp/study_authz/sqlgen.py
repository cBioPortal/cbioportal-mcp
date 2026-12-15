"""Generate and render the study-authz SQL.

``templates/1-row-policies.sql.tmpl`` is generated from ``catalog.py`` by
``row_policies_template()`` (``python -m cbioportal_mcp.study_authz generate``;
``tests/test_study_authz_sql.py`` fails on drift).
``templates/0-user-study.sql.tmpl`` is hand-written; it inlines
``templates/user-study-query.sql.tmpl`` (``user_study_template()``). Both keep
placeholders that ``render()`` fills in per database, so the same files serve
blue and green deployments.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cbioportal_mcp.study_authz.catalog import (
    DEFAULT_DENY_POLICY,
    DENIED_TABLES,
    OWNED_POLICY_PREFIX,
    ROW_POLICY_ROLE,
    STUDY_AGNOSTIC_REFERENCE_TABLES,
    STUDY_SCOPED_TABLE_PATHS,
    STUDY_SCOPED_VIEWS,
    UNRESTRICTED_OTHERS_POLICY,
    USER_STUDY_TABLE,
    AllOf,
    StudyId,
    StudyIdentifier,
    StudyPath,
    Via,
    describe,
)
from cbioportal_mcp.study_authz.groups import PLACEHOLDER_RE, validate_name

TEMPLATES = Path(__file__).resolve().parent / "templates"
USER_STUDY_TEMPLATE = TEMPLATES / "0-user-study.sql.tmpl"
USER_STUDY_QUERY_TEMPLATE = TEMPLATES / "user-study-query.sql.tmpl"
USER_STUDY_QUERY = "__USER_STUDY_QUERY__"
# The previous layout's writer (`... REFRESH ... TO user_study`); only apply's
# migration still names it (docs/study-filtering-design.md, "Migrating from user_study_refresh").
LEGACY_REFRESH_VIEW = "user_study_refresh"
ROW_POLICIES_TEMPLATE = TEMPLATES / "1-row-policies.sql.tmpl"

DB = "__CLICKHOUSE_DATABASE__"
# The role or user every policy is attached TO (Params.policy_target).
TARGET = "__POLICY_TARGET__"
USER_SETTING = "SQL_cbio_user"
# The caller's own rows plus the public ('') rows, while still valid. A
# missing setting reads as '' (public only). Nothing relies on a
# settings-profile default for SQL_cbio_user (docs/study-filtering-design.md).
USER_STUDY_MATCH = (
    f"(email = '' OR email = lowerUTF8(getSettingOrDefault('{USER_SETTING}', ''))) "
    "AND valid_until > now64(3)"
)
_PAD = "    "
# The ONE validator for identifiers that come from config/CLI (databases,
# roles, users). Validated names are also always emitted back-quoted.
# Always fullmatch: with .match(), `$` would accept a trailing newline.
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")


def validate_identifier(kind: str, value: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"{kind} must match {IDENTIFIER_RE.pattern}, got {value!r}")
    if PLACEHOLDER_RE.search(value):
        raise ValueError(f"{kind} must not contain a template placeholder, got {value!r}")
    return value


def quote_identifier(kind: str, value: str) -> str:
    """Validated identifier in back-quotes, e.g. `cbio_green`."""
    return f"`{validate_identifier(kind, value)}`"


def escape_string(value: str) -> str:
    """Body of a single-quoted ClickHouse string literal (no surrounding quotes)."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def sql_string(value: str) -> str:
    return f"'{escape_string(value)}'"


def _subquery(column: str, key: str, table: str, where: str, depth: int, db: str) -> str:
    inner = _PAD * (depth + 1)
    return (
        f"{column} IN (\n{inner}SELECT {key}\n{inner}FROM {db}.{table}\n"
        f"{inner}WHERE {where}\n{_PAD * depth})"
    )


def render_path(
    path: StudyPath, leaf: Callable[[str, int], str], db: str = DB, depth: int = 1
) -> str:
    """Boolean condition that ``path`` reaches an allowed study.

    ``leaf(column, depth)`` renders the condition on a column holding
    cancer_study_identifier; numeric cancer_study_id columns go through
    cancer_study. Subqueries repeat the full FK path instead of relying on the
    parent table's own policy, so each condition is correct on its own (and
    usable by the test-database copier, where no policies apply).
    """
    if isinstance(path, StudyIdentifier):
        return leaf(path.column, depth)
    if isinstance(path, StudyId):
        where = leaf("cancer_study_identifier", depth + 1)
        return _subquery(path.column, "cancer_study_id", "cancer_study", where, depth, db)
    if isinstance(path, Via):
        where = render_path(path.then, leaf, db, depth + 1)
        return _subquery(path.column, path.key, path.parent, where, depth, db)
    if isinstance(path, AllOf):
        inner = _PAD * (depth + 1)
        parts = f"\n{inner}AND ".join(render_path(p, leaf, db, depth + 1) for p in path.paths)
        return f"(\n{inner}{parts}\n{_PAD * depth})"
    raise TypeError(f"unknown study path {path!r}")


def _user_study_leaf(column: str, depth: int) -> str:
    return _subquery(
        column, "cancer_study_identifier", USER_STUDY_TABLE, USER_STUDY_MATCH, depth, DB
    )


def study_condition(table: str) -> str:
    return render_path(STUDY_SCOPED_TABLE_PATHS[table], _user_study_leaf)


def _policy(name: str, table: str, using: str) -> str:
    return (
        f"CREATE ROW POLICY OR REPLACE {name}\nON {DB}.{table}\nAS PERMISSIVE FOR SELECT\n"
        f"USING {using}\nTO {TARGET};"
    )


def _one_line_policy(name: str, table: str) -> str:
    return (
        f"CREATE ROW POLICY OR REPLACE {name} ON {DB}.{table} "
        f"AS PERMISSIVE FOR SELECT USING 1 TO {TARGET};"
    )


_HEADER = f"""\
-- ============================================================================
-- study-authz 1: row policies TO {TARGET} (a role or a user)
-- ============================================================================
-- GENERATED from src/cbioportal_mcp/study_authz/catalog.py by
-- `python -m cbioportal_mcp.study_authz generate` - do not edit by hand;
-- tests/test_study_authz_sql.py fails on drift. Apply after 0-user-study.sql.tmpl
-- with `python -m cbioportal_mcp.study_authz apply` (docs/study-filtering-design.md).
--
-- Every study row resolves to its cancer_study_identifier and is visible iff
-- that study is in
--   SELECT cancer_study_identifier FROM {DB}.user_study
--   WHERE {USER_STUDY_MATCH}
-- i.e. the caller's own grants plus the public ('') rows. The MCP sends the
-- verified, lower-cased caller email as the per-query setting {USER_SETTING}
-- together with readonly=1, which rejects any SETTINGS {USER_SETTING}=... the
-- query itself tries. A missing or empty setting sees public studies only.
--
-- Requires ClickHouse >= 24.10 (getSettingOrDefault) and the SQL_ custom
-- settings prefix (the server default). Every reference is qualified with the
-- database: an unqualified name in a policy subquery resolves against the
-- querying session's database. Do not grant the target CREATE TEMPORARY
-- TABLE, REMOTE / table functions, dictGet, or DEFINER views.
--
-- Policy target (TO): {TARGET}. Either the role {ROW_POLICY_ROLE} (apply
-- prepends CREATE ROLE) or an existing user. Role-targeted: the runtime user
-- must get SELECT only through the role (a direct grant + SET ROLE NONE
-- bypasses every policy).
-- User-targeted: the policies follow the user whatever its grants or roles.
--
-- Order matters: policies first, the SELECT grant last, so the target never
-- reads an unfiltered table. Idempotent (CREATE ... OR REPLACE / IF NOT
-- EXISTS). Rollback: DROP ROW POLICY IF EXISTS <name> ON {DB}.<table> for every
-- row of system.row_policies WHERE name LIKE 'cbioportal_mcp_%'.
-- ============================================================================

-- 1. Database-wide fallbacks. Permissive policies on one table are OR-ed, so a
-- table with no policy of its own stays at 0 (nothing visible): a table added
-- later, or forgotten here, fails closed. Everyone except the target (admin,
-- the refresh view's definer) keeps full access even where
-- users_without_row_policies_can_read_rows = false.
CREATE ROW POLICY OR REPLACE {UNRESTRICTED_OTHERS_POLICY}
ON {DB}.*
AS PERMISSIVE FOR SELECT
USING 1
TO ALL EXCEPT {TARGET};

CREATE ROW POLICY OR REPLACE {DEFAULT_DENY_POLICY}
ON {DB}.*
AS PERMISSIVE FOR SELECT
USING 0
TO {TARGET};

-- 2. user_study: the caller's own rows and the public ones. Every study policy
-- below reads user_study in a subquery as the caller, so this policy also keeps
-- one caller from listing another's grants.
{_policy("cbioportal_mcp_identity_user_study", USER_STUDY_TABLE, USER_STUDY_MATCH)}
"""

_VIEWS_NOTE = """\
-- 5. Views (sql/4, sql/5, sql/7): pass-through. The default-deny matches views
-- too. USING 1 on a view is safe only because every view is SQL SECURITY
-- INVOKER (sql/README.md), so the underlying tables' policies still filter the
-- rows; `python -m cbioportal_mcp.study_authz check` refuses DEFINER/NONE views."""


def row_policies_template() -> str:
    """The complete generated policy template (placeholder ``__CLICKHOUSE_DATABASE__``)."""
    out = [_HEADER.rstrip(), "", "-- 3. Study-scoped tables (catalog.STUDY_SCOPED_TABLE_PATHS)."]
    for table in sorted(STUDY_SCOPED_TABLE_PATHS):
        path = STUDY_SCOPED_TABLE_PATHS[table]
        out += ["", f"-- {table}: {describe(path)}"]
        out.append(_policy(f"cbioportal_mcp_study_{table}", table, study_condition(table)))
    out += ["", "-- 4. Study-agnostic reference data: readable by everyone (USING 1)."]
    out += [
        _one_line_policy(f"cbioportal_mcp_reference_{t}", t)
        for t in sorted(STUDY_AGNOSTIC_REFERENCE_TABLES)
    ]
    out += ["", _VIEWS_NOTE]
    out += [_one_line_policy(f"cbioportal_mcp_view_{v}", v) for v in sorted(STUDY_SCOPED_VIEWS)]
    out += [
        "",
        f"-- 6. Deliberately denied (no policy, default-deny): {', '.join(sorted(DENIED_TABLES))}.",
        "",
        "-- 7. Only now let the target read the database. With a role target, give the",
        "-- MCP user the role via `python -m cbioportal_mcp.study_authz user-sql` (role",
        "-- only, no direct grants: a direct SELECT plus SET ROLE NONE bypasses policies).",
        "-- SHOW ROW POLICIES lets the MCP's startup check (study filtering on) verify",
        "-- that these policies apply to its own user; policy text holds no emails.",
        f"GRANT SHOW ROW POLICIES ON {DB}.* TO {TARGET};",
        f"GRANT SELECT ON {DB}.* TO {TARGET};",
        "",
    ]
    return "\n".join(out)


@dataclass(frozen=True)
class Params:
    """Per-deployment values substituted into the templates."""

    database: str
    public_group: str
    app_name: str
    # cBioPortal study_availability.enabled: leave out studies the portal answers 423 for.
    study_availability: bool = False
    refresh_minutes: int = 5
    private_grace_minutes: int = 15
    # Who the policies apply TO: the restricted role (default), or one user.
    policy_target: str = ROW_POLICY_ROLE
    target_is_user: bool = False

    def __post_init__(self):
        self.validate()

    def validate(self) -> None:
        """Raise ValueError on any bad value (also re-run by apply)."""
        validate_identifier("database", self.database)
        validate_identifier("policy target", self.policy_target)
        validate_name("public group", self.public_group)
        validate_name("app name", self.app_name)
        if not isinstance(self.study_availability, bool):
            raise ValueError("study_availability must be a bool")
        if not 1 <= self.refresh_minutes <= 1440:
            raise ValueError("refresh_minutes must be in 1..1440")
        if not self.refresh_minutes < self.private_grace_minutes <= 7 * 1440:
            raise ValueError(
                "private_grace_minutes must exceed refresh_minutes (else private grants "
                "lapse between refreshes) and be at most 7 days"
            )


def render(template: str, params: Params) -> str:
    """Fill the placeholders: identifiers back-quoted, values string-escaped.

    The templates put __PUBLIC_GROUP__ / __APP_NAME__ only inside '...'
    literals, so they get the escaped literal body.
    """
    values = {
        DB: quote_identifier("database", params.database),
        TARGET: quote_identifier("policy target", params.policy_target),
        "__PUBLIC_GROUP__": escape_string(params.public_group),
        "__APP_NAME__": escape_string(params.app_name),
        "__STUDY_AVAILABILITY__": "on" if params.study_availability else "off",
        # cBioPortal's rule: a study is unavailable when its status is set and not 1.
        "__STUDY_AVAILABLE__": "ifNull(status, 1) = 1" if params.study_availability else "1",
        "__REFRESH_MINUTES__": str(int(params.refresh_minutes)),
        "__PRIVATE_GRACE_MINUTES__": str(int(params.private_grace_minutes)),
    }
    unknown = sorted(set(PLACEHOLDER_RE.findall(template)) - set(values))
    if unknown:
        raise ValueError(f"unrendered placeholders: {unknown}")
    # One pass: an inserted value is never rescanned for further tokens.
    return PLACEHOLDER_RE.sub(lambda m: values[m.group(0)], template)


_COMMENT_RE = re.compile(r"--[^\n]*")
_STRING_RE = re.compile(r"'(?:[^'\\]|\\.)*'")
_QUALIFIER_RE = re.compile(r"`([^`]*)`\s*\.")
_UNQUOTED_QUALIFIED_RE = re.compile(
    r"\b(?:FROM|JOIN|TABLE|VIEW|INTO|EXISTS)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\.", re.I
)


def assert_only_database(sql: str, database: str) -> None:
    """Defence in depth: rendered SQL may only qualify objects with ``database``.

    Every database qualifier the templates emit is back-quoted; an unquoted
    ``db.table`` after FROM/JOIN/TABLE/VIEW/INTO/EXISTS is refused too.
    Comments and string literals are ignored.
    """
    code = _STRING_RE.sub("''", _COMMENT_RE.sub("", sql))
    found = set(_QUALIFIER_RE.findall(code)) | set(_UNQUOTED_QUALIFIED_RE.findall(code))
    others = sorted(found - {database})
    if others:
        raise ValueError(f"rendered SQL references databases other than {database}: {others}")


def user_study_template() -> str:
    """0-user-study.sql.tmpl with the user_study query inlined (still templated)."""
    lines = USER_STUDY_QUERY_TEMPLATE.read_text().splitlines()
    while lines and lines[0].startswith("--"):
        lines.pop(0)  # the file's own header comment
    query = "\n".join(lines).strip()
    template = USER_STUDY_TEMPLATE.read_text()
    slot = re.compile(rf"^{USER_STUDY_QUERY}(?=;$)", re.M)
    if len(slot.findall(template)) != 2 or query.endswith(";"):
        raise ValueError("0-user-study.sql.tmpl must inline the query exactly twice")
    return slot.sub(lambda _: query, template)


def rendered_files(params: Params) -> list[tuple[str, str]]:
    """(name, SQL) in apply order. A role target is created first; a user target
    must already exist (apply checks)."""
    policies = render(ROW_POLICIES_TEMPLATE.read_text(), params)
    if not params.target_is_user:
        role = quote_identifier("policy role", params.policy_target)
        policies = f"CREATE ROLE IF NOT EXISTS {role};\n\n{policies}"
    files = [
        (USER_STUDY_TEMPLATE.name, render(user_study_template(), params)),
        (ROW_POLICIES_TEMPLATE.name, policies),
    ]
    for _, sql in files:
        assert_only_database(sql, params.database)
    return files


def statements(sql: str) -> list[str]:
    """Split a rendered file into statements.

    The templates end every statement with ';' at the end of a line and never
    end a line inside a string literal with one, so this is exact for them.
    """
    body = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    return [s.strip() for s in re.split(r";[ \t]*$", body, flags=re.M) if s.strip()]


def policy_conflicts(client, database: str, target: str) -> list[str]:
    """Row policies on ``database`` that apply would silently widen or hand over.

    - any policy not named with OWNED_POLICY_PREFIX: the catch-all
      ``USING 1 TO ALL EXCEPT <target>`` is PERMISSIVE and OR-ed with it, so a
      principal it restricts would see every row (and one TO the target would
      widen the target);
    - our own policies attached to a different target: re-applying with a new
      target would move the target's old principal into ALL EXCEPT, unfiltered.
    """
    validate_identifier("database", database)
    validate_identifier("policy target", target)
    rows = client.query(
        "SELECT short_name, table, apply_to_all, apply_to_list, apply_to_except "
        "FROM system.row_policies WHERE database = {db:String} ORDER BY short_name, table",
        parameters={"db": database},
    ).result_rows
    conflicts = []
    other_targets: dict[str, int] = {}
    for name, table, to_all, to_list, to_except in rows:
        if not name.startswith(OWNED_POLICY_PREFIX):
            conflicts.append(f"{name} ON {database}.{table or '*'} (not created by study_authz)")
            continue
        attached = list(to_except) if to_all else list(to_list)
        if attached != [target]:
            key = ", ".join(attached) or "nobody"
            other_targets[key] = other_targets.get(key, 0) + 1
    for other, count in sorted(other_targets.items()):
        conflicts.append(
            f"{count} study_authz policies on {database} are attached to {other}, not {target} "
            "(changing the target would leave the old one unfiltered; drop them first)"
        )
    return conflicts


def legacy_layout(client, database: str) -> list[str]:
    """What is left of the previous user_study layout on ``database`` (empty if none).

    That layout is a plain ``user_study`` table written by
    ``user_study_refresh`` (``REFRESH ... TO user_study``), whose refresh swap
    could make a running filtered query read zero rows. Any ``user_study``
    that is not a refreshable view without TO/APPEND counts, too.
    """
    from cbioportal_mcp.study_authz.coverage import user_study_shape_error

    validate_identifier("database", database)
    rows = client.query(
        "SELECT name, engine, create_table_query FROM system.tables "
        "WHERE database = {db:String} AND name IN {names:Array(String)}",
        parameters={"db": database, "names": [USER_STUDY_TABLE, LEGACY_REFRESH_VIEW]},
    ).result_rows
    found = {row[0]: (row[1], row[2] or "") for row in rows}
    legacy = []
    if LEGACY_REFRESH_VIEW in found:
        legacy.append(f"{LEGACY_REFRESH_VIEW} exists")
    if USER_STUDY_TABLE in found and user_study_shape_error(*found[USER_STUDY_TABLE]):
        engine = found[USER_STUDY_TABLE][0]
        legacy.append(f"{USER_STUDY_TABLE} is a {engine}, not the refreshable view")
    return legacy


def migration_statements(database: str) -> list[str]:
    """Drop the previous layout; never touches the grant tables.

    Between these drops and the end of user_study's first refresh, filtered
    queries fail (unknown table user_study) and then briefly see no private or
    public studies, so migrate a copy that serves no traffic.
    """
    db = quote_identifier("database", database)
    return [
        f"DROP VIEW IF EXISTS {db}.{LEGACY_REFRESH_VIEW} SYNC",
        f"DROP TABLE IF EXISTS {db}.{USER_STUDY_TABLE} SYNC",
    ]


def apply(client, params: Params, log=print, *, migrate: bool = False) -> None:
    """Run both rendered files, statement by statement, with an admin client.

    Before any query: re-validates the parameters and renders every file
    (single-pass substitution, then assert_only_database). Then refuses,
    before changing anything, if the database has row policies this tool does
    not own (policy_conflicts), or still has the previous user_study layout
    (legacy_layout) and ``migrate`` is false. With ``migrate``, drops that
    layout first (migration_statements); the rendered file then creates
    user_study and waits for its first refresh. Policy administration on the
    database must be serialized with apply; run `check` afterwards
    (docs/study-filtering-design.md).
    """
    params.validate()
    files = rendered_files(params)
    if (
        params.target_is_user
        and not client.query(
            "SELECT 1 FROM system.users WHERE name = {u:String}",
            parameters={"u": params.policy_target},
        ).result_rows
    ):
        raise ValueError(f"policy target user {params.policy_target} does not exist")
    conflicts = policy_conflicts(client, params.database, params.policy_target)
    if conflicts:
        raise ValueError(
            f"refusing to apply to {params.database}: study_authz owns every row policy on "
            "the database, and its catch-all USING 1 for non-targets would widen these "
            "(drop or move them first): " + "; ".join(conflicts)
        )
    legacy = legacy_layout(client, params.database)
    if legacy and not migrate:
        raise ValueError(
            f"refusing to apply to {params.database}: it has the previous user_study layout "
            f"({'; '.join(legacy)}). To migrate: take this copy out of service (the inactive "
            "blue/green database, or study filtering off), then rerun apply with --migrate, "
            f"which drops {LEGACY_REFRESH_VIEW} and the user_study table, recreates user_study "
            "as a refreshable view and waits for its first refresh (grant tables are kept); "
            "see docs/study-filtering-design.md"
        )
    if legacy:
        log(f"migrate {params.database}: {'; '.join(legacy)}")
        for statement in migration_statements(params.database):
            client.command(statement)
    for name, sql in files:
        log(f"apply  {name} -> {params.database}")
        for statement in statements(sql):
            client.command(statement)


def restricted_user_sql(
    user: str, password: str, database: str, role: str | None = ROW_POLICY_ROLE
) -> str:
    """SQL creating an MCP runtime user.

    With ``role`` (a role target): CREATE USER OR REPLACE, which drops any
    direct grant the user had, then the role as its only privilege. With
    ``role=None`` (the user will itself be the policy target, `apply
    --policy-user`): a plain CREATE USER with no role grant, which fails
    rather than replace an existing user and its grants. No settings profile
    either way: the MCP must be able to send SQL_cbio_user and readonly=1 per
    query, which a profile forcing readonly would forbid.
    """
    quser = quote_identifier("user", user)
    qdb = quote_identifier("database", database)
    if not password:
        raise ValueError("password must not be empty")
    digest = hashlib.sha256(password.encode()).hexdigest()
    create = "CREATE USER OR REPLACE" if role is not None else "CREATE USER"
    lines = [
        f"{create} {quser} IDENTIFIED WITH sha256_hash BY '{digest}'",
        f"    DEFAULT DATABASE {qdb};",
    ]
    if role is not None:
        qrole = quote_identifier("policy role", role)
        lines += [f"GRANT {qrole} TO {quser};", f"SET DEFAULT ROLE {qrole} TO {quser};"]
    return "\n".join(lines + [""])
