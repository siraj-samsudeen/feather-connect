## ADRs of this change

- `adr/0026-test-kit-in-the-flow-library.md` (accepted by the owner, 30-Nov-2026): the test kit ships in the flow library
  as `fcon_sdk.testing`, its pytest fixtures in a plugin a project turns on, with pytest as an
  optional extra, `fcon-sdk[testing]`. Design decision 1 holds the alternatives.
