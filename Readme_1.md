# Sales Report Lab

Sales Report Lab is a local dashboard for a retailer that receives purchase records in batches. It counts each purchase once and credits late arrivals to their original purchase day. The dashboard compares a full rebuild with an incremental update and shows where the second method saves work.

**Stack** · Python · Streamlit · SQLite · Matplotlib · unittest

## Architecture

```text
CSV -> sales/data.py -> validated batches -> app.py
                                             |
                                             +-> full rebuild from history
                                             +-> incremental update from the newest batch
                                             |
                                             v
                                    compare daily reports
```

- `sales/` defines the input contract and both reporting algorithms. The incremental method keeps a set of purchase IDs and a dictionary of daily totals.
- `app.py` owns the Streamlit session, upload controls and side-by-side comparison.
- `experiments.py` generates reproducible streams, validates both reports with SQLite and measures runtime and Python memory allocation.
- `data/` contains the four-row demo and the exact synthetic benchmark inputs. `results/` contains trial data, summary tables and the chart. `tests/` covers the algorithms, parser, experiment tooling and UI.

The full rebuild scans the entire history once per update. The incremental method scans the incoming batch and retains its ID index. The expected update cost is `O(N)` for `N` delivered rows versus `O(B)` for a batch of `B` rows. Both methods produce the same count and revenue for every UTC purchase day.

## Requirements and installation

Use Python 3.9 or later with `pip` and `venv`. The supplied benchmarks were recorded with CPython 3.9.12. On Windows, replace the example repository URL with the actual GitHub URL and run the following in PowerShell.

```powershell
git clone 'https://github.com/YOUR-ACCOUNT/YOUR-REPO.git' SalesReportLab
cd SalesReportLab
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On Linux or macOS, use `.venv/bin/python` in the commands below. The application runs locally with built-in example data.

## Configuration

The application does not require environment variables or API credentials. The tracked [Streamlit settings](.streamlit/config.toml) define the visual theme, disable usage statistics and bind to `127.0.0.1`. To choose a local port, add `--server.port 8502` to the run command.

CSV uploads use the header `batch_id,event_id,purchased_at,amount_kzt`. Batch IDs are positive and nondecreasing. Purchase timestamps include `Z` or a UTC offset. Amounts are integers in tenge. Repeated IDs must have the same UTC purchase day and amount.

## Run the demo

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

On Windows you can also run [Start.bat](Start.bat). Open the URL shown in the terminal, usually `http://127.0.0.1:8501`.

| Action | Expected result | Rows scanned by full and incremental methods |
|---|---|---:|
| Open **Store demo** | 2 unique purchases, KZT 20,000 | 2 and 2 |
| Click **Process next batch** | 3 unique purchases, KZT 23,000. The late sale adjusts 26 November to KZT 15,000. | 4 and 2 |
| Click **Replay last batch** | 3 unique purchases, KZT 23,000 | 6 and 2 |

To try another stream, switch to **Upload CSV** and select a file that follows [the demo format](data/demo.csv). Then process the batches one at a time.

## Tests and benchmarks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe experiments.py run --seed 2026 --repeats 5 --output results_rerun
```

All 15 tests passed on the verification machine. Both reports matched an independent SQLite query after all 154 measured batch boundaries across ten synthetic scenarios.

| Scenario | Full rebuild | Incremental |
|---|---:|---:|
| One batch of 10,000 deliveries from empty state | 6.5182 ms | 6.3823 ms |
| The same 10,000 deliveries in 100 batches | 298.0604 ms | 5.7792 ms |
| 100 additional deliveries after a history of 100,000 | 73.4127 ms | 0.0733 ms |

Times are medians over five runs and include the reporting work over the specified updates. The timed interval excludes CSV parsing, SQLite verification and UI rendering. The incremental index is already populated in the last row. The app keeps its state in memory for the current session, and the data model covers immutable purchases in one currency.

[Benchmark summary](results/summary.csv) · [Exact input data](data/experiment_inputs.zip) · [History scaling chart](results/history_scaling.png) · [Technical report](docs/Final_Report.pdf)
