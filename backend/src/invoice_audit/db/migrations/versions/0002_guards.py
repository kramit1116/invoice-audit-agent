"""append-only audit log, event notifications, role rights and read-only views"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

STATEMENTS = [
    # The audit log can only grow. The trigger also stops the table owner.
    """
    create function refuse_change() returns trigger language plpgsql as $$
    begin
      raise exception 'audit_log is append-only' using errcode = 'insufficient_privilege';
    end $$
    """,
    """
    create trigger audit_log_append_only before update or delete or truncate on audit_log
    for each statement execute function refuse_change()
    """,
    # Tell listeners about new events when the transaction commits.
    """
    create function announce_event() returns trigger language plpgsql as $$
    begin
      perform pg_notify('events', new.id::text);
      return null;
    end $$
    """,
    "create trigger event_announcement after insert on events for each row "
    "execute function announce_event()",
    """
    create function announce_job() returns trigger language plpgsql as $$
    begin
      perform pg_notify('jobs', new.invoice_id::text);
      return null;
    end $$
    """,
    "create trigger job_announcement after insert or update of status on jobs for each row "
    "when (new.status = 'queued') execute function announce_job()",
    # Application role.
    "grant usage on schema public to audit_app",
    "grant select, insert, update, delete on all tables in schema public to audit_app",
    "grant usage on all sequences in schema public to audit_app",
    "revoke update, delete, truncate on audit_log from audit_app",
    "revoke insert, update, delete on alembic_version from audit_app",
    "alter default privileges in schema public grant select, insert, update, delete on tables "
    "to audit_app",
    "alter default privileges in schema public grant usage on sequences to audit_app",
    # Read-only views for the MCP server. Users, sessions and raw document text are not in them.
    "create schema mcp",
    """
    create view mcp.invoices as
    select i.id, i.status, i.supplier_name, i.invoice_number, i.invoice_date,
           i.grand_total as total_paise, i.at_risk as at_risk_paise, i.finding_count,
           i.top_severity, i.revision, i.uploaded_at, e.data as extraction
    from public.invoices i
    left join public.extractions e on e.invoice_id = i.id and e.revision = i.revision
    """,
    """
    create view mcp.findings as
    select r.invoice_id, rule.key as rule, finding.value as finding
    from public.audit_runs r
    join public.invoices i on i.id = r.invoice_id and i.revision = r.revision
    cross join lateral jsonb_each(r.results) as rule
    cross join lateral jsonb_array_elements(rule.value) as finding
    """,
    """
    create view mcp.purchase_orders as
    select o.number, o.key, o.supplier_gstin, s.name as supplier_name, o.order_date, o.lines
    from public.purchase_orders o left join public.suppliers s on s.gstin = o.supplier_gstin
    """,
    """
    create view mcp.goods_receipts as
    select number, order_number, receipt_date, lines from public.goods_receipts
    """,
    "grant usage on schema mcp to audit_mcp",
    "grant select on all tables in schema mcp to audit_mcp",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("drop schema mcp cascade")
    op.execute("drop function announce_job cascade")
    op.execute("drop function announce_event cascade")
    op.execute("drop function refuse_change cascade")
