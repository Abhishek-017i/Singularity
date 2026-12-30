# Independent review · Week 2 Guide 01

**Pending.** Aryan Goyal built this lab. Saksham is the proposed reviewer under the repository’s backtester ownership rules. Only a teammate who did not build this lab should complete this record.

Record your name, date, Git commit, Python version and exact commands here.

Write every prediction before running the combined checks or reading saved results. Use the kit’s prices, weights and rates. For the hand calculation, reconstruct one complete trade including the fee and closing mark. Save the predictions before adding observations.

| Case | My prediction | Observed result or error | Pass / fail |
|---|---|---|---|
| Six sessions by hand | | | |
| Base and repeat run | | | |
| Hold | | | |
| Crossover | | | |
| Free | | | |
| Stress | | | |
| Shuffled rows | | | |
| Cash cap | | | |
| Future decision | | | |
| Duplicate | | | |
| Missing | | | |
| Overweight | | | |
| Changed close in kit verifier | | | |
| Changed close in team strategy | | | |
| Custom exit and idle days | | | |

From the repository root, point the first command at your extracted kit. Run the two targeted tests to check our own strategy and custom case. The kit verifier uses its bundled strategy.

```powershell
python backtester/lab2/check_lab.py "$HOME/Downloads/W2Guide01"
python -m pytest -v backtester/lab2/tests/test_strategy.py::test_changed_close_preserves_earlier_signals_and_same_open backtester/lab2/tests/test_replay.py::test_exit_then_idle_and_last_signal
```

For an additional manual check, copy prices.csv to a temporary folder. Change A’s high and close on 8 January to 131 and 130. Generate crossover decisions and replay both versions using the README commands. Compare decisions before 8 January and fills through that morning. Record the first changed row.

- Hand calculation and first changed row
- Problems, fix commit and rerun evidence
- Checks still outstanding
- Reviewer signature and date
