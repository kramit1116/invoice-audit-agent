# Progress

Working notes for whoever continues this.

## Done

- Design, GST sources, money, GSTIN, dated rate table (unverified, see known problems).
- Synthetic data generator (train, dev, test layouts, attack split), rules reader, local model reader,
  cascade, evaluation runner.
- Postgres schema and migrations, three database roles, LangGraph worker with leased jobs, crash test.
- FastAPI service (sessions, roles, review, SSE), read-only MCP server, Next.js UI.
- Compose file, CI workflow, browser tests, screenshots, README, design notes.
- Claude provider with a hard 3 USD stop and stubbed tests.
- Kaggle script and metadata for the GPU evaluation.

## Next

1. Run `eval/kaggle/` (lead): gives local-model and cascade numbers on the test split. Copy the JSON
   into `results/`, then replace the "pending" cells in the README.
2. CI (backend, web, stack with images and browser tests) was green on 25de4e6; recheck after changes.
3. Compare `gst/data/rates.json` with the official notifications and remove the "unverified" notes.
4. Optional paid run: `invoice-audit eval --reader claude --split dev --limit 20 --confirm` and log it
   below.
5. Fine-tuning data export for project 12: the generator already writes `train.jsonl` with labels.

## API spend (hard limit 3.00 USD for the whole project)

| Date | Run | Invoices | Cost (USD) | Total so far |
|---|---|---|---|---|
| | none yet (no key available) | 0 | 0.00 | 0.00 |

## Known problems

- Rate table rebuilt from memory; official sites were blocked. Unverified.
- Rules reader reads none of the unseen-layout invoices correctly (by design of the experiment; the
  model has to earn its place).
- Local model and cascade have no test-split result yet.
- Container images are built only in CI, never by hand.
- A value copied from an injected note is found on the page and is not marked unsupported
  (pinned by `test_injection.py`).
- Rules false-alarm figures differ between the laptop run and the cloud run; not investigated.
