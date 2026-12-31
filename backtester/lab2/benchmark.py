"""Time three complete CLI replays of a deterministic synthetic market."""
from datetime import date, timedelta
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


def generate(prices, weights):
    with prices.open("w") as bars, weights.open("w") as targets:
        bars.write("date,ticker,open,high,low,close,volume\n")
        targets.write("date,ticker,target_weight\n")
        for i in reversed(range(1250)):
            day = date(2021, 1, 1) + timedelta(days=i)
            for j in range(50):
                price = (500 + j * 18 + (i + j) % 10) / 100
                bars.write(f"{day},T{j:02},{price},{price+1},{price-1},{price},5000\n")
                weight = "0.01" if (i + j) % 2 else "0.03"
                targets.write(f"{day},T{j:02},{weight}\n")


def main():
    with TemporaryDirectory() as tmp:
        prices, weights = Path(tmp, "prices.csv"), Path(tmp, "weights.csv")
        generate(prices, weights)
        command = [sys.executable, Path(__file__).with_name("replay.py"),
                   prices, weights, "0.001", "0.002"]
        times = []
        previous = None
        for _ in range(3):
            start = perf_counter()
            output = subprocess.check_output(command)
            times.append(perf_counter() - start)
            if previous is not None and output != previous:
                raise RuntimeError("Ledger changed between runs")
            previous = output
        lines = output.splitlines()
        days = sum(line.startswith(b"DAY ") for line in lines)
        fills = sum(line.startswith(b"FILL ") for line in lines)
        if days != 1250 or not fills or days + fills != len(lines):
            raise RuntimeError("Unexpected ledger structure")
        print(f"{days} sessions, {fills} fills, three identical ledgers")
        print("Seconds", [round(t, 3) for t in times], "median", round(median(times), 3))


if __name__ == "__main__":
    main()
