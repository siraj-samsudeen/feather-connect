"""The SDK contract's version: which contract a package targets, and whether this library runs it (#49 round 3).

The contract is the set of signatures between a package's code and the hub (declarations,
`Source`, `Destination`, the blocks and changes between them). It is versioned: a package states
the version it was written for (in its `fcon.toml`, #52), and the host and the project commands
refuse one this library does not support, through `check_contract`.
"""

from fcon_sdk.errors import FlowCodeError

CONTRACT = 1  # the contract this library writes to (#49 rounds 3 to 6)
SUPPORTED_CONTRACTS = (1,)


def check_contract(package: str, stated: int) -> None:
    """Refuses a package that targets a contract this library does not support.

    Raises `FlowCodeError` with the code `contract-not-supported`, naming both.
    """
    if stated in SUPPORTED_CONTRACTS:
        return
    supported = " and ".join(str(each) for each in SUPPORTED_CONTRACTS)
    raise FlowCodeError(
        "contract-not-supported",
        package,
        f"the package targets contract {stated}, and this flow library supports contract {supported}",
        f"Install a flow library that supports contract {stated}, or write the package for contract {CONTRACT}.",
    )
