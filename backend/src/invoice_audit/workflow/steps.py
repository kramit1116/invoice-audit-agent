"""What each workflow step does to the database.

Every step may run twice: LangGraph repeats a step when the worker died before its checkpoint was
saved. So each write is either keyed by (invoice, revision) and skipped when it exists, or guarded
by a status that only changes once. Each step also checks, inside its own transaction, that this
worker still holds the job.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from invoice_audit.audit.context import AuditContext, financial_year
from invoice_audit.audit.duplicates import normalise_number
from invoice_audit.audit.engine import changed_records, money_at_risk, ordered, rerun, run_rules
from invoice_audit.audit.lookup import find_records
from invoice_audit.db.models import (
    AuditEntry,
    AuditRun,
    Decision,
    DocumentRow,
    Event,
    ExtractionRow,
    InvoiceRow,
    Job,
    MatchRow,
    Payable,
    RegisterEntry,
)
from invoice_audit.db.records import DatabaseRecords
from invoice_audit.db.session import Sessions
from invoice_audit.documents.layout import Line, document_lines
from invoice_audit.documents.limits import Limits
from invoice_audit.documents.model import Document
from invoice_audit.documents.reader import read_document
from invoice_audit.domain.findings import Finding
from invoice_audit.domain.invoice import Extraction, Invoice
from invoice_audit.domain.records import Records
from invoice_audit.extraction.corrections import apply_corrections
from invoice_audit.extraction.doubts import find_doubts
from invoice_audit.extraction.provider import Provider
from invoice_audit.extraction.readers import Reader
from invoice_audit.storage import FileStore
from invoice_audit.telemetry import FINDINGS
from invoice_audit.workflow.note import write_note


class LostLease(RuntimeError):
    """Another worker has taken this job. Stop without writing anything."""


class AlreadyPaid(RuntimeError):
    """This supplier, number and financial year already has a payment."""


class NotPayable(RuntimeError):
    """The invoice lacks a number or a date, so nothing could stop a second payment."""


def payment_key(invoice: Invoice, records: Records, extraction: Extraction) -> tuple[str, str, str]:
    """Supplier, number key and financial year: what makes a payment unique.

    The early check in the review service and the payable use this one function, so they cannot
    look for different suppliers. Raises NotPayable while the number or the date is unknown.
    """
    if invoice.invoice_number is None:
        raise NotPayable("The invoice number is missing. Type it in before approving.")
    if invoice.invoice_date is None:
        raise NotPayable("The invoice date is missing. Type it in before approving.")
    supplier = supplier_gstin(records, extraction) or invoice.supplier_gstin
    return (
        supplier or "unknown",
        normalise_number(invoice.invoice_number),
        financial_year(invoice.invoice_date),
    )


def supplier_gstin(records: Records, extraction: Extraction) -> str | None:
    printed = extraction.invoice.supplier_gstin
    if any(supplier.gstin == printed for supplier in records.suppliers):
        return printed
    return records.order.supplier_gstin if records.order else None


def add_event(db: Session, invoice_id: uuid.UUID, kind: str, **data: Any) -> None:
    db.add(Event(invoice_id=invoice_id, kind=kind, data=data))


def add_system_entry(db: Session, invoice_id: uuid.UUID, action: str, **details: Any) -> None:
    db.add(AuditEntry(actor="system", action=action, invoice_id=invoice_id, details=details))


@dataclass(slots=True)
class Steps:
    sessions: Sessions
    files: FileStore
    reader: Reader
    limits: Limits
    job_id: uuid.UUID
    worker: str
    note_provider: Provider | None = None

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with self.sessions.begin() as db:
            held = db.scalar(
                select(Job.id)
                .where(Job.id == self.job_id, Job.worker == self.worker, Job.status == "running")
                .with_for_update()
            )
            if held is None:
                raise LostLease(str(self.job_id))
            yield db

    # --- extract ----------------------------------------------------------------------------

    def extract(self, invoice_id: uuid.UUID, revision: int) -> None:
        with self._transaction() as db:
            if db.get(ExtractionRow, (invoice_id, revision)) is not None:
                return
            digest = self._invoice(db, invoice_id).sha256
            changed = db.execute(
                update(InvoiceRow)
                .where(InvoiceRow.id == invoice_id, InvoiceRow.status == "queued")
                .values(status="processing", version=InvoiceRow.version + 1)
                .returning(InvoiceRow.id)
            ).first()
            if changed:
                add_event(db, invoice_id, "status", status="processing")
        lines = self._read_pages(invoice_id, digest)
        reading = self.reader.read(lines)  # outside a transaction: this can take a minute
        with self._transaction() as db:
            db.execute(
                insert(ExtractionRow)
                .values(
                    invoice_id=invoice_id,
                    revision=revision,
                    reader=reading.extraction.reader,
                    data=reading.extraction.model_dump(mode="json"),
                )
                .on_conflict_do_nothing()
            )

    def _read_pages(self, invoice_id: uuid.UUID, digest: str) -> list[Line]:
        with self.sessions() as db:
            stored = db.get(DocumentRow, invoice_id)
            if stored is not None:
                return document_lines(Document.model_validate(stored.data))
        document = read_document(
            self.files.original(digest), self.files.folder(digest), self.limits
        )
        with self._transaction() as db:
            db.execute(
                insert(DocumentRow)
                .values(invoice_id=invoice_id, data=document.model_dump(mode="json"))
                .on_conflict_do_nothing()
            )
        return document_lines(document)

    # --- validate ---------------------------------------------------------------------------

    def validate(self, invoice_id: uuid.UUID, revision: int) -> None:
        """Check the stored extraction and copy its header to the queue columns."""
        with self._transaction() as db:
            extraction = self._extraction(db, invoice_id, revision)
            invoice = extraction.invoice
            db.execute(
                update(InvoiceRow)
                .where(InvoiceRow.id == invoice_id)
                .values(
                    revision=revision,
                    supplier_name=invoice.supplier_name,
                    invoice_number=invoice.invoice_number,
                    invoice_date=invoice.invoice_date,
                    grand_total=invoice.grand_total,
                )
            )
            add_event(
                db, invoice_id, "read", revision=revision, doubts=len(find_doubts(extraction))
            )

    # --- match ------------------------------------------------------------------------------

    def match(self, invoice_id: uuid.UUID, revision: int) -> None:
        """Choose the records to compare with, and enter this invoice in the register.

        Two copies of one invoice can arrive at the same moment. The lock makes one of them wait, so
        the second one always sees the first.
        """
        with self._transaction() as db:
            if db.get(MatchRow, (invoice_id, revision)) is not None:
                return
            extraction = self._extraction(db, invoice_id, revision)
            source = DatabaseRecords(db, invoice_id)
            supplier = self._supplier_gstin(find_records(extraction.invoice, source), extraction)
            if supplier is not None:
                db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(supplier, 0))))
            records = find_records(extraction.invoice, source)
            db.add(
                MatchRow(
                    invoice_id=invoice_id,
                    revision=revision,
                    records=records.model_dump(mode="json"),
                )
            )
            if supplier is not None:
                self._register(db, invoice_id, supplier, extraction, records)

    _supplier_gstin = staticmethod(supplier_gstin)

    @staticmethod
    def _register(
        db: Session,
        invoice_id: uuid.UUID,
        supplier: str,
        extraction: Extraction,
        records: Records,
    ) -> None:
        invoice = extraction.invoice
        context = AuditContext(extraction, records)
        billed = {
            str(match.order_line_no): str(invoice.lines[match.invoice_index].quantity or 0)
            for match in context.line_matches
            if match.order_line_no is not None
        }
        values = {
            "supplier_gstin": supplier,
            "invoice_number": invoice.invoice_number,
            "invoice_date": invoice.invoice_date,
            "grand_total": invoice.grand_total,
            "order_number": records.order.number if records.order else None,
            "billed": billed,
        }
        db.execute(
            insert(RegisterEntry)
            .values(
                id=str(invoice_id),
                invoice_id=invoice_id,
                registered_at=func.clock_timestamp(),  # after the lock, not at transaction start
                **values,
            )
            .on_conflict_do_update(index_elements=[RegisterEntry.id], set_=values)
        )

    # --- audit ------------------------------------------------------------------------------

    def audit(self, invoice_id: uuid.UUID, revision: int) -> None:
        with self._transaction() as db:
            if db.get(AuditRun, (invoice_id, revision)) is not None:
                return
            extraction = self._extraction(db, invoice_id, revision)
            records = self._records(db, invoice_id, revision)
            context = AuditContext(extraction, records, self._text(db, invoice_id))
            results, rules_run = self._run_rules(db, context, invoice_id, revision)
            findings = ordered(results)
            at_risk = money_at_risk(findings, extraction.invoice.grand_total)
            db.add(
                AuditRun(
                    invoice_id=invoice_id,
                    revision=revision,
                    results={
                        name: [finding.model_dump(mode="json") for finding in group]
                        for name, group in results.items()
                    },
                    rules_run=rules_run,
                    at_risk=at_risk,
                )
            )
            db.execute(
                update(InvoiceRow)
                .where(InvoiceRow.id == invoice_id)
                .values(
                    at_risk=at_risk,
                    finding_count=len(findings),
                    top_severity=findings[0].severity if findings else None,
                    headline=findings[0].title if findings else None,
                    # The name on file reads better than capitals or a misread scan.
                    supplier_name=context.supplier.name
                    if context.supplier
                    else extraction.invoice.supplier_name,
                )
            )
            add_system_entry(
                db,
                invoice_id,
                "audited",
                revision=revision,
                rules_run=len(rules_run),
                findings=[finding.code.value for finding in findings],
            )
        for finding in findings:
            FINDINGS.labels(finding.code.value).inc()

    def _run_rules(
        self, db: Session, context: AuditContext, invoice_id: uuid.UUID, revision: int
    ) -> tuple[dict[str, list[Finding]], list[str]]:
        """After a correction, run only the rules that read something that changed."""
        previous = db.get(AuditRun, (invoice_id, revision - 1))
        if previous is None:
            results = run_rules(context)
            return results, list(results)
        changed = set(db.get_one(ExtractionRow, (invoice_id, revision)).changed)
        changed |= changed_records(self._records(db, invoice_id, revision - 1), context.records)
        before = load_results(previous)
        after, names = rerun(context, before, changed)
        return after, names

    # --- explain ----------------------------------------------------------------------------

    def explain(self, invoice_id: uuid.UUID, revision: int) -> None:
        with self.sessions() as db:
            run = db.get_one(AuditRun, (invoice_id, revision))
            if run.note_author is not None:
                return
            invoice = self._extraction(db, invoice_id, revision).invoice
            findings = ordered(load_results(run))
        note, author = write_note(invoice, findings, self.note_provider)
        with self._transaction() as db:
            db.execute(
                update(AuditRun)
                .where(AuditRun.invoice_id == invoice_id, AuditRun.revision == revision)
                .values(note=note, note_author=author)
            )

    # --- review -----------------------------------------------------------------------------

    def open_review(self, invoice_id: uuid.UUID, problem: str | None = None) -> None:
        with self._transaction() as db:
            opened = db.execute(
                update(InvoiceRow)
                .where(InvoiceRow.id == invoice_id, InvoiceRow.status != "needs_review")
                .values(status="needs_review", version=InvoiceRow.version + 1, problem=problem)
                .returning(InvoiceRow.id)
            ).first()
            if opened:
                add_event(db, invoice_id, "status", status="needs_review")

    def correct(self, invoice_id: uuid.UUID, revision: int, decision_id: uuid.UUID) -> int:
        """Store the corrected fields as the next revision. The old one stays as it was."""
        with self._transaction() as db:
            decision = db.get_one(Decision, decision_id)
            if decision.applied_at is None:
                extraction = self._extraction(db, invoice_id, revision)
                corrected, changed = apply_corrections(extraction, decision.corrections)
                db.add(
                    ExtractionRow(
                        invoice_id=invoice_id,
                        revision=revision + 1,
                        reader=extraction.reader,
                        data=corrected.model_dump(mode="json"),
                        changed=sorted(changed),
                    )
                )
                decision.applied_at = func.now()
        return revision + 1

    def finalise(self, invoice_id: uuid.UUID, revision: int, decision_id: uuid.UUID) -> None:
        """Carry out an approval or rejection, once."""
        try:
            with self._transaction() as db:
                decision = db.get_one(Decision, decision_id)
                if decision.applied_at is not None:
                    return
                if decision.action == "approve":
                    self._create_payable(db, invoice_id, revision)
                else:
                    db.execute(
                        update(RegisterEntry)
                        .where(RegisterEntry.invoice_id == invoice_id)
                        .values(active=False)
                    )
                status = "approved" if decision.action == "approve" else "rejected"
                db.execute(
                    update(InvoiceRow)
                    .where(InvoiceRow.id == invoice_id)
                    .values(status=status, version=InvoiceRow.version + 1, problem=None)
                )
                decision.applied_at = func.now()
                add_event(db, invoice_id, "status", status=status)
                if status == "approved":
                    add_system_entry(db, invoice_id, "payable_created", revision=revision)
        except NotPayable:
            with self._transaction() as db:
                db.get_one(Decision, decision_id).applied_at = func.now()
                add_system_entry(db, invoice_id, "payment_refused", reason="number or date missing")
            raise
        except IntegrityError as error:
            if "one_payment" not in str(error.orig):
                raise
            with self._transaction() as db:
                db.get_one(Decision, decision_id).applied_at = func.now()
                add_system_entry(db, invoice_id, "payment_refused", reason="already paid")
            raise AlreadyPaid from error

    def _create_payable(self, db: Session, invoice_id: uuid.UUID, revision: int) -> None:
        extraction = self._extraction(db, invoice_id, revision)
        invoice = extraction.invoice
        records = self._records(db, invoice_id, revision)
        supplier, number_key, year = payment_key(invoice, records, extraction)
        db.add(
            Payable(
                invoice_id=invoice_id,
                supplier_gstin=supplier,
                number_key=number_key,
                financial_year=year,
                amount=invoice.grand_total or 0,
            )
        )
        db.flush()

    # --- loading ----------------------------------------------------------------------------

    @staticmethod
    def _invoice(db: Session, invoice_id: uuid.UUID) -> InvoiceRow:
        return db.get_one(InvoiceRow, invoice_id)

    @staticmethod
    def _extraction(db: Session, invoice_id: uuid.UUID, revision: int) -> Extraction:
        return Extraction.model_validate(db.get_one(ExtractionRow, (invoice_id, revision)).data)

    @staticmethod
    def _records(db: Session, invoice_id: uuid.UUID, revision: int) -> Records:
        return Records.model_validate(db.get_one(MatchRow, (invoice_id, revision)).records)

    @staticmethod
    def _text(db: Session, invoice_id: uuid.UUID) -> tuple[str, ...]:
        document = Document.model_validate(db.get_one(DocumentRow, invoice_id).data)
        return tuple(line.text for line in document_lines(document))


def load_results(run: AuditRun) -> dict[str, list[Finding]]:
    return {
        name: [Finding.model_validate(finding) for finding in group]
        for name, group in run.results.items()
    }
