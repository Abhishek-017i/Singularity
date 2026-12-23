"""Build and sample the NSE development universe.

Current index constituents introduce survivorship bias in historical backtests.
This development universe is not a historically unbiased universe. Historical
research requires point-in-time constituent membership, including delisted
securities and changes in index composition.
"""

import argparse
import os
from collections import deque
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile
import pandas as pd


CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
CSV_FILES = {
    "large_cap": CONFIG_DIR / "ind_nifty100list.csv",
    "mid_cap": CONFIG_DIR / "ind_niftymidcap150list.csv",
    "small_cap": CONFIG_DIR / "ind_niftysmallcap250list.csv",
    "nifty500": CONFIG_DIR / "ind_nifty500list.csv",
}
REQUIRED_COLUMNS = {
    "Company Name",
    "Industry",
    "Symbol",
    "Series",
    "ISIN Code",
}
CAP_SEGMENTS = ("large_cap", "mid_cap", "small_cap")
STOCKS_PER_SEGMENT = 20
DEFAULT_SEED = 42
DEFAULT_OUTPUT_PATH = CONFIG_DIR / "universe.csv"
EXPORT_COLUMNS = (
    "ticker", "yahoo_ticker", "company_name", "industry", "market_cap_group", "isin"
)


def validate_constituents(df: pd.DataFrame, path: Path) -> None:
    if df.empty:
        raise ValueError(f"{path.name}: No constituent rows found")

    missing_columns = REQUIRED_COLUMNS - set(df.columns)

    if missing_columns:
        raise ValueError(
            f"{path.name}: Missing required columns {sorted(missing_columns)}"
        )

    missing_values = []
    for column in sorted(REQUIRED_COLUMNS):
        values = df[column].astype("string").str.strip()
        if values.isna().any() or values.eq("").any():
            missing_values.append(column)

    if missing_values:
        raise ValueError(f"{path.name}: Missing or blank values in {missing_values}")

    for column in ("Symbol", "ISIN Code"):
        identifiers = df[column].astype("string").str.strip()
        duplicates = identifiers[identifiers.duplicated(keep=False)]
        if not duplicates.empty:
            raise ValueError(
                f"{path.name}: Duplicate {column} values {sorted(set(duplicates))}"
            )


def load_constituents(path: Path) -> pd.DataFrame:
    try:
        df = pd.read_csv(path, dtype=str)
    except (
        OSError,
        pd.errors.EmptyDataError,
        pd.errors.ParserError,
        UnicodeDecodeError,
    ) as exc:
        raise ValueError(
            f"{path.name}: CSV reading failed: {exc}"
        ) from exc

    if not isinstance(df.index, pd.RangeIndex):
        raise ValueError(f"{path.name}: CSV row fields do not match the header")

    validate_constituents(df, path)

    return df


def filter_eq(df: pd.DataFrame) -> pd.DataFrame:
    return df.loc[df["Series"] == "EQ"].copy()


def load_universe() -> dict[str, pd.DataFrame]:
    universe = {}

    for name, path in CSV_FILES.items():
        universe[name] = filter_eq(load_constituents(path))

    return universe


def report_eligible_counts(universe: dict[str, pd.DataFrame]) -> None:
    for name, df in universe.items():
        print(f"{name}: {len(df)} eligible securities")

    print(f"total: {len(universe['nifty500'])} eligible securities")


def select_stocks(
    universe: dict[str, pd.DataFrame], seed: int = DEFAULT_SEED
) -> dict[str, pd.DataFrame]:
    """Select EQ stocks by industry rounds, using a local seeded generator.

    Segments are processed in CAP_SEGMENTS order. Previously selected symbols
    and ISINs are excluded from subsequent selections.
    """
    rng = Random(seed)
    used_symbols = set()
    used_isins = set()
    selected = {}

    for segment in CAP_SEGMENTS:
        if segment not in universe:
            raise ValueError(f"{segment}: Missing constituent universe")

        candidates = filter_eq(universe[segment]).sort_values(
            ["Symbol", "ISIN Code", "Industry"]
        ).reset_index(drop=True)
        industries = candidates["Industry"].astype("string").str.strip()
        groups = candidates.groupby(industries).indices
        industry_order = sorted(groups)
        rng.shuffle(industry_order)

        queues = {}
        for industry in industry_order:
            positions = list(groups[industry])
            rng.shuffle(positions)
            queues[industry] = deque(positions)

        chosen = []
        while len(chosen) < STOCKS_PER_SEGMENT:
            count_before_round = len(chosen)
            for industry in industry_order:
                queue = queues[industry]
                while queue:
                    position = queue.popleft()
                    row = candidates.iloc[position]
                    symbol = str(row["Symbol"]).strip()
                    isin = str(row["ISIN Code"]).strip()
                    if symbol in used_symbols or isin in used_isins:
                        continue

                    chosen.append(position)
                    used_symbols.add(symbol)
                    used_isins.add(isin)
                    break

                if len(chosen) == STOCKS_PER_SEGMENT:
                    break

            if len(chosen) == count_before_round:
                raise ValueError(
                    f"{segment}: Insufficient eligible unique EQ securities. "
                    f"Required {STOCKS_PER_SEGMENT}, selected {len(chosen)} "
                    "after excluding duplicate symbols and ISIN codes."
                )

        selected[segment] = candidates.iloc[chosen].reset_index(drop=True)

    return selected


def export_universe(
    selected: dict[str, pd.DataFrame], output_path: Path = DEFAULT_OUTPUT_PATH
) -> Path:
    """Validate and atomically export the selected development universe."""
    output_path = Path(output_path)
    if output_path.resolve() in {path.resolve() for path in CSV_FILES.values()}:
        raise ValueError(f"{output_path}: Cannot overwrite a constituent CSV")

    if set(selected) != set(CAP_SEGMENTS):
        raise ValueError(f"Expected exactly these market-cap groups: {CAP_SEGMENTS}")

    frames = []
    for segment in CAP_SEGMENTS:
        frame = selected[segment]
        if len(frame) != STOCKS_PER_SEGMENT:
            raise ValueError(
                f"{segment}: Expected {STOCKS_PER_SEGMENT} selected securities, got {len(frame)}"
            )
        validate_constituents(frame, Path(segment))
        if not frame["Series"].eq("EQ").all():
            raise ValueError(f"{segment}: Selected securities must all be EQ series")

        exported = frame.loc[:, ["Symbol", "Company Name", "Industry", "ISIN Code"]].rename(columns={
            "Symbol": "ticker",
            "Company Name": "company_name",
            "Industry": "industry",
            "ISIN Code": "isin",
        })
        exported = exported.assign(
            yahoo_ticker=exported["ticker"].astype("string") + ".NS",
            market_cap_group=segment,
        )
        frames.append(exported.loc[:, list(EXPORT_COLUMNS)].sort_values("ticker"))

    combined = pd.concat(frames, ignore_index=True)
    for column in ("ticker", "isin"):
        identifiers = combined[column].astype("string").str.strip()
        duplicates = identifiers[identifiers.duplicated(keep=False)]
        if not duplicates.empty:
            raise ValueError(f"Duplicate {column} values across groups: {sorted(set(duplicates))}")

    # The temporary file must be on the same filesystem as the destination.
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=output_path.parent,
            prefix=f".{output_path.name}.", suffix=".tmp", delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            combined.to_csv(temporary_file, index=False, lineterminator="\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    return output_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Select the NSE development universe")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args()
    universe = load_universe()
    report_eligible_counts(universe)
    selected = select_stocks(universe, seed=args.seed)
    for name, df in selected.items():
        print(f"{name}: {len(df)} selected, {df['Industry'].nunique()} industries")
    print(f"total: {sum(len(df) for df in selected.values())} selected securities")
    output_path = export_universe(selected, args.output)
    print(f"Exported universe to {output_path}")
