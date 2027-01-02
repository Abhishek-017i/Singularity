# Week 2 Practice Lab02 Server (`exchange/lab2_practice/`)

Strictly separate practice implementation for the `W2Guide02` wire format (fixed port `8765`, `ok`/`error`/`quantity`/`kind` fields). Do **not** mix with production Contract 2 v1.0 (`exchange/main.py`).

Reuses the unmodified, independently validated Week 1 `exchange/order_book.py`.

## Run & Verify

```powershell
# Terminal 1
python exchange/lab2_practice/exchange.py --port 8765

# Terminal 2 (official W2Guide02 checker)
python path/to/W2Guide02/verify.py
```

Verified result against official `Singularity_Week2_Lab02.zip` (`W2Guide02/verify.py`):

```text
PASS | 9 accepted requests, 6 rejected, 5 trades, final bid 99 x 1
```
