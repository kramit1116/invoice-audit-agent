# Progress

Working notes for whoever continues this. Newest state at the top of each section.

## Done

- Design, GST sources, money, GSTIN and rate table.

## Now

- Local end-to-end slice: read a clean PDF, audit it, approve it.

## Next

1. Synthetic data generator, rules-only reader, local model reader.
2. Postgres, worker with LangGraph, crash test, API, MCP server, UI.
3. Full local evaluation.
4. Claude as a third reader (only after the local slice works):
   - off by default; a fresh clone must run with no keys;
   - check model ids, prices and structured output in the official docs first;
   - fixed small sample, synthetic invoices only, report accuracy, latency and real cost per invoice;
   - estimate before each run and log the actual spend below;
   - test that logs and traces never contain the key.

## API spend (hard limit 3.00 USD for the whole project)

| Date | Run | Invoices | Cost (USD) | Total so far |
|---|---|---|---|---|
| | none yet | 0 | 0.00 | 0.00 |

## Known problems

- None recorded yet.
