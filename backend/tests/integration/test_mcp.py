"""Talk to the MCP server the way an assistant would: a child process and an MCP client."""

import asyncio
import os
import random
import sys
from typing import Any

import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from invoice_audit.domain.findings import Code
from invoice_audit.synth.errors import inject
from invoice_audit.synth.world import CaseFactory

from .conftest import World


def talk(world: World, *calls: tuple[str, dict[str, Any]]) -> tuple[list[Any], list[Any]]:
    """Start the server, list its tools, make the calls and return both."""

    async def run() -> tuple[list[Any], list[Any]]:
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "invoice_audit.cli", "mcp"],
            env={**os.environ, "APP_MCP_DATABASE_URL": world.urls.mcp},
        )
        async with Client(stdio_client(server)) as client:
            tools = (await client.list_tools()).tools
            return list(tools), [await client.call_tool(name, args) for name, args in calls]

    return asyncio.run(asyncio.wait_for(run(), timeout=30))


def test_tools_are_read_only_and_none_can_decide(world: World) -> None:
    tools, _ = talk(world)
    assert {tool.name for tool in tools} == {
        "search_invoices",
        "read_findings",
        "get_purchase_order",
    }
    for tool in tools:
        assert tool.annotations.read_only_hint is True
        parameters = set(tool.input_schema["properties"])
        assert parameters.isdisjoint({"action", "decision", "reason", "corrections"})


def test_an_assistant_can_look_up_an_invoice_and_its_order(
    world: World, factory: CaseFactory, rng: random.Random
) -> None:
    case = inject(factory.make(), (Code.QUANTITY_ABOVE_RECEIPT,), rng, factory)
    invoice_id = str(world.upload(case))
    world.worker().run_once()
    order = case.records.order
    assert order is not None
    _, (search, nothing, findings, purchase, unknown) = talk(
        world,
        ("search_invoices", {"words": case.bill.seller.name[:6], "status": "needs_review"}),
        ("search_invoices", {"min_rupees_at_risk": 99999999}),
        ("read_findings", {"invoice_id": invoice_id}),
        ("get_purchase_order", {"number": order.number}),
        ("get_purchase_order", {"number": "TPL/PO/25-26/9999"}),
    )
    assert [hit["id"] for hit in search.structured_content["invoices"]] == [invoice_id]
    assert nothing.structured_content == {"invoices": [], "total_matches": 0}
    (finding,) = findings.structured_content["findings"]
    assert finding["code"] == "receipt.quantity_above"
    assert any(label.startswith("Receipt GRN-") for label in finding["records"])
    lines = purchase.structured_content["lines"]
    assert len(lines) == len(order.lines)
    assert any(line["ordered"] != line["received"] for line in lines)
    assert unknown.is_error


@pytest.mark.parametrize(
    "statement",
    [
        "update public.invoices set status = 'approved'",
        "insert into public.decisions (action) values ('approve')",
        "select email from public.users",
        "select data from public.documents",
        "set default_transaction_read_only = off; delete from public.payables",
        "create table public.x (a int)",
    ],
)
def test_the_database_itself_stops_the_mcp_role(world: World, statement: str) -> None:
    engine = create_engine(world.urls.mcp)
    with engine.connect() as db, pytest.raises(DBAPIError):
        db.execute(text(statement))
    engine.dispose()
