# fcon-sdk

The flow library of Feather Connect: `import fcon_sdk as fc`. It imports neither the server nor the
command line (ADR 0002). The contract it implements is issue #49's design; its version is
`fc.CONTRACT`.

```python
from typing import Literal

import fcon_sdk as fc


class CrmSettings(fc.Settings):
    batch_size: int = 500
    region: Literal["eu", "in"] = "in"
    token: fc.Secret = fc.Secret("crm_token")      # a name; its value comes from the environment


class Crm(fc.Destination):
    repeat_safe = "idempotency_key"                 # how sending a change twice does no harm
    settings = CrmSettings

    def write_each(self, ctx, change):              # or write(ctx, block) for bulk writes
        return fc.Outcome("applied")


orders = fc.Dataset("orders", source=ShopDatabase("shop.orders"), key="order_id",
                    partition=fc.ByDay("created_at"), change=fc.Cursor("updated_at"),
                    shape={"order_id": int, "total": Decimal})
flow = fc.Flow("orders-sync", orders, to=[Warehouse("dw"), Crm("crm")], schedule="*/15 * * * *")
```

- **Declarations** (`Dataset`, `Flow`, `Route`) are plain data, checked when they are made: a
  mistake raises `fc.FlowCodeError` with `code`, `where`, `message` and `fix`.
- **Connectors** subclass `fc.Source` (`read`, optionally `partitions`, `fetch`, `list_all`) or
  `fc.Destination` (`write` or `write_each`, `find` when it searches first).
- **Settings** resolve from the environment, else the project, else the code:
  `CrmSettings.resolve(project=..., environment=..., secrets=...)` gives the values and the layer
  that set each.
- **The catalog:** `fc.write_catalog(path, fc.import_declarations("shop_flows"), package="shop-flows",
  version="1.0")` writes the file `fcon catalog record` takes.
- **The shared core**, `fcon_sdk.core`: fingerprints, the shape check, a record's partition, keys
  and idempotency keys, order, split pieces, `maybe_sent` and the order of `find()` calls. The
  server and the in-memory engine both run it (ADR 0025).
