import random

import pytest

from invoice_audit.synth.bill import Case
from invoice_audit.synth.world import CaseFactory


@pytest.fixture
def factory() -> CaseFactory:
    return CaseFactory(seed=7, prefix="test")


@pytest.fixture
def case(factory: CaseFactory) -> Case:
    return factory.make()


@pytest.fixture
def rng() -> random.Random:
    return random.Random(7)
