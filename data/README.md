# Data Pipeline (`data/`)

- **Builder:** Abhishek
- **Validator:** Saksham
- **Purpose:** Scrape, clean, adjust for splits/bonuses, sanity-check, and store daily NSE prices for 50+ stocks (Contract 1: `date, ticker, open, high, low, close, volume`).
- **Raw Data Pipeline Pointer:** The offline raw historical data pipeline (universe, calendar, BhavCopy acquisition, normalization, identity, quality, Parquet storage, Contract 1 export, incremental updates) lives in `research/data_pipeline/`, with acceptance status and documented limitations in `research/docs/final_pipeline_acceptance.md`.
