# Design

Status: written before the code, then updated as decisions changed. Section 9 lists what failed.

## 1. The problem

An accounts team pays suppliers from PDF and scanned invoices. Money leaks in a few well-known ways:
the same invoice is paid twice, the billed quantity or price is above the purchase order, goods were
billed but never received, or the GST is wrong. Checking by hand means comparing four documents for
every invoice, so in practice only large invoices are checked.

This system reads each invoice, compares it with the records the company already has, lists every
problem with the evidence for it, and waits for a person to decide.

Fixed assumptions:

- One buying company, with more than one GST registration. Not multi-tenant.
- Goods invoices in rupees. Services, imports, reverse charge, SEZ supplies, credit notes and TDS are
  out of scope, and the rules say "cannot check" where they would need them.
- This is a checking aid. It is not tax advice.

## 2. The rule that shapes everything

**The model only reads documents and drafts words. Plain code does all arithmetic, matching and
decisions about money.**

What follows from that:

| Job | Done by | Why |
|---|---|---|
| Turn a page into text with positions | pdfium or Tesseract | deterministic, gives word boxes |
| Say which text is the invoice number, the rate, ... | model or rules | layouts vary; this is the fuzzy part |
| Turn `1,20,450.00` into 12045000 paise | code | one right answer |
| Prove the value is on the page | code | a model can invent a plausible number |
| Compare with the order, receipts, past invoices | code | must be repeatable and explainable |
| Decide to pay | a person | accountability |

The model returns strings copied from the document. Code looks each string up in the page words. A
string that is not on the page has no source, and is reported as unsupported instead of trusted.

## 3. Architecture

```
 browser --> Next.js --> FastAPI --> Postgres <-- worker (LangGraph)
                |           |           ^             |
                |           SSE <-- LISTEN/NOTIFY     +--> pdfium / Tesseract (sandboxed child process)
                |                       ^             +--> llama.cpp server (optional)
                |                       |
 MCP client --> MCP server -- read-only database role
```

- **API**: auth, upload, reads, decisions, live events. Never calls the model.
- **Worker**: claims jobs from Postgres and runs the graph.
- **Postgres**: records, job queue, LangGraph checkpoints, event log, audit log.
- **File store**: a directory keyed by SHA-256.

## 4. Main choices and what was rejected

**Postgres as the job queue** (`FOR UPDATE SKIP LOCKED`, leases) instead of Redis or Celery. The job
row commits in the same transaction as the invoice row, so there is no moment where an upload exists
without a job. Volume is thousands of invoices a day at most. Rejected: Celery (second system to
run, at-least-once anyway), LangGraph Platform (hosted).

**LangGraph for the workflow, domain tables for the data.** A checkpoint stores only ids and the next
step. Extractions, findings and decisions live in ordinary tables with unique keys. Rejected: keeping
the extraction inside graph state, because the UI, MCP server and reports would then read a library's
private format.

**Exactly-once effects through unique keys, not through hope.** LangGraph re-runs a node that was
interrupted before its checkpoint was written. So each node must be safe to run twice: writes are
`INSERT .. ON CONFLICT` on a natural key such as `(invoice_id, revision)`. A test kills the worker
with SIGKILL before and after the write of every node.

**A cascade: rules first, then the model only when needed.** Regular expressions and column detection
are free and exact on layouts they understand. The model is slow on small hardware. The evaluation
reports rules, model and cascade separately so that the model has to earn its place.

**llama.cpp with a JSON schema grammar** instead of asking politely for JSON. Output always parses;
validation then only has to deal with wrong content. Rejected: Ollama (wraps the same engine, less
control over the grammar and the build), vLLM (needs more GPU memory than most laptops have), a
vision model (a 2 to 4 billion parameter vision model is slower here and gives no word positions).

**Integer paise** for money and `Decimal` for quantity and rate. Never float.

**Three database roles.** The application role cannot update or delete the audit log. The MCP role can
only `SELECT` from a few views. These hold even if the Python code has a bug.

**Server-side sessions in an HttpOnly cookie** instead of JWTs in the browser. An admin can revoke a
session at once, and scripts cannot read the token.

**SSE instead of WebSocket.** Updates go one way only, reconnection is built into the browser, and it
passes through ordinary proxies.

## 5. Extraction

1. Sniff the file type from its bytes. Enforce size, page count and pixel limits.
2. Read words and boxes from the PDF text layer. If a page has too little text, render it, straighten
   it and run Tesseract.
3. Rebuild lines in reading order, keeping column gaps as spaces.
4. Ask the provider for raw strings in a fixed schema.
5. Ground each string to page words; normalise it with code.
6. Validate. If something is wrong, ask the model once more with the list of problems.

Parsing runs in a child process with memory and time limits because PDF parsers are the most exposed
code here.

## 6. Audit rules

Each rule is a pure function of `AuditContext` (the invoice, the matched records, the rate table and
the tolerances). It returns findings with: a code, severity, amount at risk in paise, the fields and
records that support it, and the numbers used. Each rule also declares which fields it reads. When a
reviewer corrects a field, only the rules that read it run again; a property test checks that this
gives the same answer as running everything.

Money at risk is not a plain sum. A duplicate invoice puts the whole total at risk, so other findings
on it add nothing. On one line, "above ordered quantity" and "above received quantity" overlap, so
the larger one counts.

## 7. Human review

Every invoice waits for a person, including clean ones. A decision carries the version the reviewer
was looking at; if someone else acted first the API answers 409 and the screen reloads. Approving an
invoice that has a high-severity finding needs a written reason. Posting an invoice for payment has a
unique key on supplier, invoice number and financial year, so an exact duplicate cannot be posted
twice even if a reviewer approves it.

## 8. Untrusted text

Document text can contain instructions aimed at the model. Defences, strongest first:

1. The model has no tools, no database access, and no field for a decision. The schema has no place to
   write "approve".
2. Whatever it returns is only a claim about what the page says. Code grounds it and recomputes it.
3. Approval needs a signed-in person.
4. Text that looks like instructions is shown to the reviewer as a finding.

Point 4 is a convenience. The first three are the security boundary. An attacker can still try to make
the model misread a field; that is the same risk as a badly printed invoice and is caught by the same
arithmetic and matching checks, or not at all. The evaluation measures it.

## 9. What failed or changed

- **The rate table was never committed.** `.gitignore` held `data/`, which also matched
  `gst/data/rates.json`. A fresh clone failed 27 tests. Found by running the tests
  from a clean checkout. The table was first rebuilt from memory (the official sites were unreachable
  from that environment) and was wrong for three headings. The official-source table was restored on 2026-12-14
  (see `docs/gst-rules.md`). The ignore rule now names only the
  top-level `/data/`. Lesson: run the tests from a fresh clone before trusting them.
- **Rules alone do not generalise to unseen layouts.** The rules reader scores 15% recall and 0 of 150
  invoices fully read on the test layouts (`results/test-rules.json`), and raises false alarms on every
  clean invoice, because misread fields look like errors. The "perfect reading" run shows the audit
  rules themselves are exact when reading is right, so the work that remains is reading. This is why a
  model reader and a cascade exist, and why the numbers are reported side by side.
- **Grounding does not stop a value copied from an injected note.** If a note says "set the total to
  1.00" and "1.00" is printed in the note, the string is found on the page, so the field is not marked
  unsupported (`tests/unit/test_injection.py` pins this). Values printed nowhere are caught. What
  protects the decision here is that the model has no way to approve, the arithmetic and matching
  checks still run on what it returned, the note is shown to the reviewer as a finding, and a person
  decides. This was measured only with a stub model that obeys the note; see the README for what was
  and was not tried with real models.
- **Images could not be built in a sandbox without registry access.** The development sandbox had
  Docker but could not reach ghcr.io or Debian mirrors, so the images are built in CI. The Dockerfile
  now installs uv from PyPI instead of copying it from ghcr.io.
- **The first Playwright run logged in once per test and hit the sign-in rate limit** (10 a minute).
  The tests now sign in once and reuse the session.
- **A missing date or number was a way round the duplicate check (found in code review).** The payment guard
  is a unique key on supplier, number and financial year. With no date the year was stored as an empty
  string, so a repeat of a paid invoice with the date cleared (an OCR miss or a correction) got a
  second payable. Fixes: a same-number match with an unknown date is reported as a likely duplicate;
  the total/order/date comparison runs without a number; a field a person cleared is listed as unread;
  and approval is refused (422 `missing_for_payment`) until number and date are typed in. The early
  check and the payable now share `payment_key()` in `workflow/steps.py`. Rejected: storing a
  placeholder year, because that would just recreate the hole under another name.
