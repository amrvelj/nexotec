import pytest


@pytest.fixture(autouse=True)
def _contracts_can_be_signed(contract_fixed_texts):
    """KAN-1329: tests here sign and print contracts; see `contract_fixed_texts`."""
