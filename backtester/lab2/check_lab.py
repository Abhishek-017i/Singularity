"""Check generated decisions, repeatability and saved ledgers against Lab 01."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def check(actual, expected, label):
    if actual.splitlines() != expected.read_text(encoding="utf-8").splitlines():
        raise SystemExit(f"Mismatch in {label} against {expected}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="Extracted W2Guide01 folder")
    kit = parser.parse_args().kit.resolve()
    prices = kit / "prices.csv"
    saved = HERE / "outputs"
    with TemporaryDirectory() as tmp:
        for case in ("base", "hold", "cross", "stress"):
            weights = kit / "weights.csv"
            if case in ("hold", "cross"):
                weights = Path(tmp, case + ".csv")
                subprocess.run([sys.executable, HERE / "strategy.py", "--data", prices,
                                "--mode", case, "--out", weights], check=True)
                for folder in (saved, kit):
                    check(weights.read_text(), folder / weights.name, case)
            slip = "0.002" if case == "stress" else "0.000"
            cmd = [sys.executable, HERE / "replay.py", prices, weights, "0.001", slip]
            first = subprocess.check_output(cmd)
            if first != subprocess.check_output(cmd):
                raise SystemExit(f"Non-repeatable output for {case}")
            ledger = first.decode("utf-8")
            check(ledger, saved / f"{case}_fee0.001_slip{slip}.txt", case)
            check(ledger, kit / "tests" / case / "expected.txt", case)
            print("PASS", case, ledger.splitlines()[-1], flush=True)
    subprocess.run([sys.executable, "verify.py", sys.executable, HERE / "replay.py"],
                   cwd=kit, check=True)


if __name__ == "__main__":
    main()
