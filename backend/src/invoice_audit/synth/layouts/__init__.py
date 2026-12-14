"""Invoice layouts, split so that the test layouts are never used for development."""

import random
from collections.abc import Callable

from invoice_audit.domain.invoice import RawInvoice
from invoice_audit.synth.bill import Bill
from invoice_audit.synth.layouts.test import counterfoil, letterhead
from invoice_audit.synth.layouts.train import banner, ledger, modern, typewriter

Layout = Callable[[Bill, random.Random, list[str]], tuple[bytes, RawInvoice]]

LAYOUTS: dict[str, dict[str, Layout]] = {
    "train": {"ledger": ledger, "modern": modern, "typewriter": typewriter},
    "dev": {"banner": banner},
    "test": {"letterhead": letterhead, "counterfoil": counterfoil},
}
