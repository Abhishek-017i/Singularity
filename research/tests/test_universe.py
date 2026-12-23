import csv
import io
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from research.data_pipeline import universe


HEADER = ["Company Name", "Industry", "Symbol", "Series", "ISIN Code"]
EQ_ROW = ["Alpha Ltd", "Technology", "ALPHA", "EQ", "INE000000001"]


class UniverseTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "constituents.csv"

    def write_csv(self, rows, header=HEADER):
        with self.path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(header)
            writer.writerows(rows)

    def test_valid_csv(self):
        self.write_csv([EQ_ROW])
        df = universe.load_constituents(self.path)
        self.assertEqual(df.columns.tolist(), HEADER)
        self.assertEqual(df.iloc[0].tolist(), EQ_ROW)

    def test_numeric_symbol_preserves_leading_zeros(self):
        row = EQ_ROW.copy()
        row[2] = "00123"
        self.write_csv([row])
        self.assertEqual(universe.load_constituents(self.path).iloc[0]["Symbol"], "00123")

    def test_extra_csv_field_is_rejected(self):
        self.write_csv([["extra", *EQ_ROW]])
        with self.assertRaisesRegex(ValueError, "CSV row fields do not match the header"):
            universe.load_constituents(self.path)

    def test_missing_required_columns(self):
        for index, column in enumerate(HEADER):
            with self.subTest(column=column):
                self.write_csv([EQ_ROW[:index] + EQ_ROW[index + 1:]],
                               HEADER[:index] + HEADER[index + 1:])
                with self.assertRaisesRegex(ValueError, f"Missing required columns.*{column}"):
                    universe.load_constituents(self.path)

    def test_missing_and_blank_values(self):
        for index, column in enumerate(HEADER):
            for value in ("", "   ", "\t"):
                with self.subTest(column=column, value=value):
                    row = EQ_ROW.copy()
                    row[index] = value
                    self.write_csv([row])
                    with self.assertRaisesRegex(ValueError, f"Missing or blank values.*{column}"):
                        universe.load_constituents(self.path)

    def test_duplicate_symbols(self):
        for symbol in ("ALPHA", " ALPHA "):
            with self.subTest(symbol=symbol):
                self.write_csv([EQ_ROW, ["Beta Ltd", "Finance", symbol, "BE", "INE000000002"]])
                with self.assertRaisesRegex(ValueError, "Duplicate Symbol.*ALPHA"):
                    universe.load_constituents(self.path)

    def test_duplicate_isin_codes(self):
        for isin in ("INE000000001", " INE000000001 "):
            with self.subTest(isin=isin):
                self.write_csv([EQ_ROW, ["Beta Ltd", "Finance", "BETA", "EQ", isin]])
                with self.assertRaisesRegex(ValueError, "Duplicate ISIN Code.*INE000000001"):
                    universe.load_constituents(self.path)

    def test_completely_empty_csv(self):
        self.path.write_text("", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "constituents.csv: CSV reading failed"):
            universe.load_constituents(self.path)

    def test_header_only_csv(self):
        self.write_csv([])
        with self.assertRaisesRegex(ValueError, "constituents.csv: No constituent rows found"):
            universe.load_constituents(self.path)

    def test_nonexistent_file(self):
        with self.assertRaisesRegex(ValueError, "constituents.csv: CSV reading failed") as error:
            universe.load_constituents(self.path)
        self.assertIsInstance(error.exception.__cause__, FileNotFoundError)

    def test_permission_error(self):
        self.write_csv([EQ_ROW])
        with patch.object(universe.pd, "read_csv", side_effect=PermissionError("Access denied")):
            with self.assertRaisesRegex(ValueError, "constituents.csv: CSV reading failed") as error:
                universe.load_constituents(self.path)
        self.assertIsInstance(error.exception.__cause__, PermissionError)

    def test_malformed_csv(self):
        self.path.write_text(",".join(HEADER) + '\n"unclosed', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "constituents.csv: CSV reading failed"):
            universe.load_constituents(self.path)

    def test_invalid_encoding(self):
        self.path.write_bytes(b"\xff\xfe\xfa")
        with self.assertRaisesRegex(ValueError, "constituents.csv: CSV reading failed") as error:
            universe.load_constituents(self.path)
        self.assertIsInstance(error.exception.__cause__, UnicodeDecodeError)

    def test_filter_eq_series(self):
        self.write_csv([EQ_ROW,
                        ["Beta Ltd", "Finance", "BETA", "BE", "INE000000002"],
                        ["Gamma Ltd", "Realty", "GAMMA", "RR", "INE000000003"]])
        raw = universe.load_constituents(self.path)
        eligible = universe.filter_eq(raw)
        self.assertEqual(eligible["Symbol"].tolist(), ["ALPHA"])
        self.assertEqual(len(raw), 3)

    def test_no_eligible_securities(self):
        self.write_csv([["Beta Ltd", "Finance", "BETA", "BE", "INE000000002"]])
        with patch.object(universe, "CSV_FILES", {"large_cap": self.path}):
            self.assertTrue(universe.load_universe()["large_cap"].empty)

    def test_validation_precedes_filtering(self):
        self.write_csv([EQ_ROW, ["Beta Ltd", "Finance", "ALPHA", "BE", "INE000000002"]])
        with patch.object(universe, "CSV_FILES", {"large_cap": self.path}):
            with self.assertRaisesRegex(ValueError, "Duplicate Symbol"):
                universe.load_universe()

    def test_count_reporting(self):
        self.write_csv([EQ_ROW])
        raw = universe.load_constituents(self.path)
        output = io.StringIO()
        with redirect_stdout(output):
            universe.report_eligible_counts({name: raw for name in universe.CSV_FILES})
        self.assertEqual(output.getvalue().splitlines(), [
            "large_cap: 1 eligible securities",
            "mid_cap: 1 eligible securities",
            "small_cap: 1 eligible securities",
            "nifty500: 1 eligible securities",
            "total: 1 eligible securities",
        ])

    def test_original_constituent_counts(self):
        eligible = universe.load_universe()
        self.assertEqual({name: len(df) for name, df in eligible.items()}, {
            "large_cap": 100, "mid_cap": 149, "small_cap": 247, "nifty500": 496,
        })
        for df in eligible.values():
            self.assertTrue(df["Series"].eq("EQ").all())
        segments = [set(eligible[name]["Symbol"]) for name in ("large_cap", "mid_cap", "small_cap")]
        self.assertEqual(set.union(*segments), set(eligible["nifty500"]["Symbol"]))
        self.assertEqual(sum(map(len, segments)), 496)

    def test_original_constituent_records_match_nifty500(self):
        def records(path):
            with path.open(encoding="utf-8-sig", newline="") as file:
                return Counter(tuple(row[column] for column in HEADER) for row in csv.DictReader(file))

        segments = Counter()
        for name in universe.CAP_SEGMENTS:
            segments.update(records(universe.CSV_FILES[name]))
        self.assertEqual(sum(segments.values()), 500)
        self.assertEqual(segments, records(universe.CSV_FILES["nifty500"]))
        self.assertEqual(len({row[2] for row in segments}), 500)
        self.assertEqual(len({row[4] for row in segments}), 500)


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eligible = universe.load_universe()

    def make_segments(self, rows_per_segment=40):
        return {
            segment: universe.pd.DataFrame([
                [f"Company {segment_index}-{i}", f"Industry {i % 5}",
                 f"S{segment_index}-{i}", "EQ", f"ISIN{segment_index}-{i}"]
                for i in range(rows_per_segment)
            ], columns=HEADER)
            for segment_index, segment in enumerate(universe.CAP_SEGMENTS)
        }

    def assert_same_selection(self, left, right):
        for segment in universe.CAP_SEGMENTS:
            universe.pd.testing.assert_frame_equal(left[segment], right[segment])

    def test_selection_counts_and_unique_identifiers(self):
        selected = universe.select_stocks(self.eligible)
        self.assertEqual(list(selected), list(universe.CAP_SEGMENTS))
        for segment, frame in selected.items():
            self.assertEqual(len(frame), 20)
            self.assertTrue(frame["Series"].eq("EQ").all())
            self.assertTrue(set(frame["Symbol"]) <= set(self.eligible[segment]["Symbol"]))
        combined = universe.pd.concat(selected.values())
        self.assertEqual(len(combined), 60)
        self.assertTrue(combined["Symbol"].is_unique)
        self.assertTrue(combined["ISIN Code"].is_unique)

    def test_default_seed_and_reproducibility(self):
        first = universe.select_stocks(self.eligible)
        self.assert_same_selection(first, universe.select_stocks(self.eligible, seed=42))
        self.assert_same_selection(first, universe.select_stocks(self.eligible))
        different = universe.select_stocks(self.eligible, seed=43)
        self.assertTrue(any(
            set(first[name]["Symbol"]) != set(different[name]["Symbol"])
            for name in universe.CAP_SEGMENTS
        ))

    def test_input_order_independence(self):
        reversed_input = {
            name: frame.iloc[::-1].reset_index(drop=True)
            for name, frame in reversed(list(self.eligible.items()))
        }
        self.assert_same_selection(
            universe.select_stocks(self.eligible), universe.select_stocks(reversed_input)
        )

    def test_real_industry_coverage(self):
        selected = universe.select_stocks(self.eligible)
        for name, frame in selected.items():
            with self.subTest(segment=name):
                self.assertEqual(frame["Industry"].nunique(),
                                 min(20, self.eligible[name]["Industry"].nunique()))

    def test_round_robin_balances_industries(self):
        segments = self.make_segments()
        for frame in universe.select_stocks(segments).values():
            self.assertEqual(frame["Industry"].value_counts().tolist(), [4] * 5)
            for start in range(0, 20, 5):
                self.assertEqual(frame.iloc[start:start + 5]["Industry"].nunique(), 5)

    def test_round_robin_continues_after_industry_exhaustion(self):
        segments = self.make_segments()
        for frame in segments.values():
            frame.loc[:, "Industry"] = "Common"
            frame.loc[0, "Industry"] = "Rare"
        for frame in universe.select_stocks(segments).values():
            self.assertEqual(frame["Industry"].value_counts().to_dict(), {"Common": 19, "Rare": 1})
            self.assertEqual(frame.iloc[:2]["Industry"].nunique(), 2)

    def test_more_industries_than_selection_slots(self):
        segments = self.make_segments()
        for frame in segments.values():
            frame["Industry"] = [f"Industry {i}" for i in range(len(frame))]
        for frame in universe.select_stocks(segments).values():
            self.assertEqual(frame["Industry"].nunique(), 20)

    def test_cross_segment_duplicate_prevention(self):
        segments = self.make_segments()
        first = segments["large_cap"].iloc[:20].copy()
        segments["large_cap"] = first
        mid = segments["mid_cap"]
        mid.loc[0, "Symbol"] = " " + first.iloc[0]["Symbol"] + " "
        mid.loc[1, "ISIN Code"] = first.iloc[1]["ISIN Code"]
        small = segments["small_cap"]
        small.loc[0, "Symbol"] = first.iloc[2]["Symbol"]
        small.loc[1, "ISIN Code"] = " " + first.iloc[3]["ISIN Code"] + " "
        selected = universe.select_stocks(segments)
        combined = universe.pd.concat(selected.values())
        self.assertEqual(len(combined), 60)
        for column in ("Symbol", "ISIN Code"):
            self.assertTrue(combined[column].str.strip().is_unique)
        for name in ("mid_cap", "small_cap"):
            self.assertFalse(set(selected[name]["Company Name"]) &
                             set(segments[name].iloc[:2]["Company Name"]))

    def test_insufficient_EQ_securities(self):
        segments = self.make_segments(rows_per_segment=20)
        segments["mid_cap"].loc[0, "Series"] = "BE"
        with self.assertRaisesRegex(ValueError, "mid_cap: Insufficient.*Required 20, selected 19"):
            universe.select_stocks(segments)

    def test_insufficient_unique_securities(self):
        segments = self.make_segments(rows_per_segment=20)
        segments["small_cap"].loc[0, "ISIN Code"] = segments["large_cap"].iloc[0]["ISIN Code"]
        with self.assertRaisesRegex(ValueError, "small_cap: Insufficient.*Required 20, selected 19"):
            universe.select_stocks(segments)

    def test_input_is_not_modified(self):
        segments = self.make_segments()
        original = {name: frame.copy(deep=True) for name, frame in segments.items()}
        universe.select_stocks(segments)
        self.assert_same_selection(segments, original)


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eligible = universe.load_universe()
        cls.selection = universe.select_stocks(cls.eligible, seed=42)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "universe.csv"
        self.selected = {name: frame.copy(deep=True) for name, frame in self.selection.items()}

    def read_export(self):
        with self.path.open(encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            return reader.fieldnames, list(reader)

    def test_schema_counts_and_original_identifiers(self):
        self.assertEqual(universe.export_universe(self.selected, self.path), self.path)
        header, rows = self.read_export()
        self.assertEqual(header, [
            "ticker", "yahoo_ticker", "company_name", "industry", "market_cap_group", "isin"
        ])
        self.assertEqual(len(rows), 60)
        self.assertEqual(len({row["ticker"] for row in rows}), 60)
        self.assertEqual(len({row["isin"] for row in rows}), 60)
        self.assertTrue(all(value.strip() for row in rows for value in row.values()))
        expected = []
        for segment in universe.CAP_SEGMENTS:
            for _, row in self.selected[segment].sort_values("Symbol").iterrows():
                expected.append({
                    "ticker": row["Symbol"], "yahoo_ticker": row["Symbol"] + ".NS",
                    "company_name": row["Company Name"], "industry": row["Industry"],
                    "market_cap_group": segment, "isin": row["ISIN Code"],
                })
            self.assertEqual(sum(row["market_cap_group"] == segment for row in rows), 20)
        self.assertEqual(rows, expected)

    def test_utf8_and_fixed_line_endings(self):
        self.selected["large_cap"].loc[0, "Company Name"] = 'Café, "Industries"'
        universe.export_universe(self.selected, self.path)
        contents = self.path.read_bytes()
        self.assertIn('Café'.encode("utf-8"), contents)
        self.assertNotIn(b"\r\n", contents)
        self.assertTrue(contents.endswith(b"\n"))
        _, rows = self.read_export()
        self.assertIn('Café, "Industries"', [row["company_name"] for row in rows])

    def test_repeated_export_and_input_order_independence(self):
        universe.export_universe(self.selected, self.path)
        first = self.path.read_bytes()
        repeated = universe.select_stocks(self.eligible, seed=42)
        universe.export_universe(repeated, self.path)
        self.assertEqual(self.path.read_bytes(), first)
        reordered = {name: frame.iloc[::-1] for name, frame in reversed(list(repeated.items()))}
        universe.export_universe(reordered, self.path)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_generated_universe_matches_sources_and_shuffled_selection(self):
        output = universe.DEFAULT_OUTPUT_PATH.read_bytes()
        with universe.DEFAULT_OUTPUT_PATH.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        source_records = {}
        for name, path in universe.CSV_FILES.items():
            with path.open(encoding="utf-8-sig", newline="") as file:
                source_records[name] = {row["Symbol"]: row for row in csv.DictReader(file)}

        self.assertEqual(len(rows), 60)
        self.assertEqual(Counter(row["market_cap_group"] for row in rows),
                         {name: 20 for name in universe.CAP_SEGMENTS})
        self.assertEqual(len({row["ticker"] for row in rows}), 60)
        self.assertEqual(len({row["isin"] for row in rows}), 60)
        for row in rows:
            original = source_records[row["market_cap_group"]][row["ticker"]]
            self.assertEqual(original, source_records["nifty500"][row["ticker"]])
            self.assertEqual(original["Series"], "EQ")
            self.assertEqual(row["company_name"], original["Company Name"])
            self.assertEqual(row["industry"], original["Industry"])
            self.assertEqual(row["isin"], original["ISIN Code"])
            self.assertEqual(row["yahoo_ticker"], row["ticker"] + ".NS")

        for seed in (0, 1, 2):
            with self.subTest(shuffle_seed=seed):
                shuffled = {name: frame.sample(frac=1, random_state=seed).reset_index(drop=True)
                            for name, frame in self.eligible.items()}
                universe.export_universe(universe.select_stocks(shuffled, seed=42), self.path)
                self.assertEqual(self.path.read_bytes(), output)

    def test_invalid_counts_and_groups(self):
        variants = [
            {**self.selected, "large_cap": self.selected["large_cap"].iloc[:-1]},
            {**self.selected, "large_cap": universe.pd.concat([
                self.selected["large_cap"], self.selected["large_cap"].iloc[:1]
            ]), "mid_cap": self.selected["mid_cap"].iloc[:-1]},
            {name: frame for name, frame in self.selected.items() if name != "small_cap"},
            {**self.selected, "nifty500": self.selected["large_cap"]},
        ]
        for selection in variants:
            with self.subTest(groups=list(selection), counts=[len(frame) for frame in selection.values()]):
                with self.assertRaisesRegex(ValueError, "Expected"):
                    universe.export_universe(selection, self.path)
                self.assertFalse(self.path.exists())

    def test_invalid_missing_fields_and_series(self):
        frame = self.selected["large_cap"]
        for column in HEADER:
            for value in (None, "", "   "):
                with self.subTest(column=column, value=value):
                    invalid = frame.copy()
                    invalid.loc[0, column] = value
                    with self.assertRaisesRegex(ValueError, "Missing or blank values"):
                        universe.export_universe({**self.selected, "large_cap": invalid}, self.path)
                    self.assertFalse(self.path.exists())
        with self.assertRaisesRegex(ValueError, "Missing required columns"):
            universe.export_universe({**self.selected, "large_cap": frame.drop(columns="Symbol")}, self.path)
        frame.loc[0, "Series"] = "BE"
        with self.assertRaisesRegex(ValueError, "must all be EQ"):
            universe.export_universe(self.selected, self.path)
        self.assertFalse(self.path.exists())

    def test_duplicate_identifiers_across_groups(self):
        for column, label in (("Symbol", "ticker"), ("ISIN Code", "isin")):
            for padded in (False, True):
                with self.subTest(column=column, padded=padded):
                    mid = self.selected["mid_cap"].copy()
                    duplicate = self.selected["large_cap"].iloc[0][column]
                    mid.loc[0, column] = f" {duplicate} " if padded else duplicate
                    with self.assertRaisesRegex(ValueError, f"Duplicate {label} values across groups"):
                        universe.export_universe({**self.selected, "mid_cap": mid}, self.path)
                    self.assertFalse(self.path.exists())

    def test_invalid_export_preserves_existing_file(self):
        universe.export_universe(self.selected, self.path)
        original = self.path.read_bytes()
        self.selected["small_cap"].loc[0, "Symbol"] = ""
        with self.assertRaises(ValueError):
            universe.export_universe(self.selected, self.path)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_partial_write_failure_preserves_existing_file(self):
        universe.export_universe(self.selected, self.path)
        original = self.path.read_bytes()

        def fail_after_partial_write(file, **kwargs):
            file.write("incomplete data")
            raise OSError("simulated write failure")

        with patch.object(universe.pd.DataFrame, "to_csv", side_effect=fail_after_partial_write):
            with self.assertRaisesRegex(OSError, "simulated write failure"):
                universe.export_universe(self.selected, self.path)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_atomic_replace_failure_cleans_temporary_file(self):
        universe.export_universe(self.selected, self.path)
        original = self.path.read_bytes()
        with patch.object(universe.os, "replace", side_effect=PermissionError("simulated replace failure")):
            with self.assertRaisesRegex(PermissionError, "simulated replace failure"):
                universe.export_universe(self.selected, self.path)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_prevents_overwriting_constituent_file(self):
        self.path.write_text("original constituent data", encoding="utf-8")
        with patch.object(universe, "CSV_FILES", {"large_cap": self.path}):
            with self.assertRaisesRegex(ValueError, "Cannot overwrite a constituent CSV"):
                universe.export_universe(self.selected, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "original constituent data")


if __name__ == "__main__":
    unittest.main()
