## ADRs of this change

- `adr/0027-project-files-and-command-answers.md` (accepted by the owner, 30-Nov-2026): `pyproject.toml`
  holds the package's name and version, `fcon.toml` the contract and the project's settings by
  dataset or route, `fcon.local.toml` the local settings and secrets; every project command
  answers with one report, as text through the error helper or as JSON of a documented form.
  Design decisions 1, 2 and 4 hold the alternatives.
