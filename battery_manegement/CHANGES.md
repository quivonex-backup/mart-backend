# CHANGES.md — current iteration only

## Iteration: 23 — Fix renamed product length field in legacy order routes (2027-01-01)

Goal: fix AUDIT S13 — `order/views.py` read `product.lenghts`, which product migration 0024 renamed to `length`, so the legacy Shiprocket routes crashed with AttributeError (HTTP 500).

Files changed:
- `order/views.py` — `product.lenghts` -> `product.length` in `get_shipping_rates` (`order/shipping-rates/`) and in the payload builder used by `create_full_shiprocket_order` (`order/create-shiprocket-order/`). Nothing else touched.
- `shiprocket/tests.py` — new test: `order/shipping-rates/` returns 200 and sends the product's length (12) to the rate calculator.
- `AUDIT.md` — S13 marked fixed.

Behaviour impact: these two legacy routes now run instead of returning 500. They still behave as before otherwise (and `order/shipping-rates/` still needs a login since iteration 22). Only `order/shipping-rates/` is covered by a test; `order/create-shiprocket-order/` was fixed by the same one-word change but not exercised (it calls Shiprocket).
Migrations: none. Env vars: none.

Verification: `python manage.py test commission shiprocket payment order state` — 38 tests OK on SQLite. No other `lenghts` references remain in the code (only old migrations).

Remaining (AUDIT S7 leftovers, S8, S10): Shiprocket return-method duplicates/prints, refund/Razorpay webhook gap, stock gaps.
