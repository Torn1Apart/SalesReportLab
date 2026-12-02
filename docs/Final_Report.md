# Efficient Sales Reporting with Duplicate and Late-Arriving Events

A retailer needs daily sales totals after every delivery of purchase records. Two arrivals can describe the same purchase, and a purchase can reach the system after its business day has closed.

### Research question

How much work can a reporting service avoid by retaining the identities of purchases it has already counted? The objective is to minimize the cost of refreshing a daily report subject to an exactness constraint. Every distinct purchase must contribute its amount once, to its UTC purchase date.

### Approach

Sales Report Lab compares two in-memory Python algorithms on identical event streams. The baseline rebuilds the report from the entire received history. The incremental method retains a set of accepted purchase IDs and a dictionary of daily totals. A local Streamlit application lets a reviewer step through incoming batches, replay one and inspect the two results.

### Measured result

After a history of 100,000 deliveries, the next 100 deliveries took 73.413 ms to rebuild and 0.073 ms to apply incrementally, using the median of five runs on the benchmark host. Both produced the same daily report. The independently checked data sets include replayed IDs and purchases dated earlier than their delivery.

### Decision

Incremental updates suit a frequently refreshed report when a reliable purchase ID and enough memory for its history are available. Full reconstruction remains useful for recovering state, verifying incremental output, or calculating a single report from a completed file. The full method also makes it possible to audit the result from its source records.


## Data contract and worked example

The CSV file is an ordered log of deliveries. Each row belongs to one batch. Batch order represents arrival order, while the timestamp determines the UTC calendar day that receives credit for the purchase.

| Field | Meaning |
| --- | --- |
| batch_id | Positive batch number. Rows of each batch arrive together in ascending batch order. |
| event_id | A purchase identifier that the sender reuses on retries. |
| purchased_at | ISO timestamp with a time-zone offset. Convert it to UTC before extracting the date. |
| amount_kzt | Nonnegative amount in whole Kazakhstani tenge. Integer arithmetic preserves exact sums. |

### An independently checkable stream

| Batch | ID | UTC day | KZT | Meaning |
| --- | --- | --- | --- | --- |
| 1 | A | 26 Nov 2026 | 12,000 | First delivery |
| 1 | B | 27 Nov 2026 | 8,000 | First delivery |
| 2 | A | 26 Nov 2026 | 12,000 | Repeat of A |
| 2 | C | 26 Nov 2026 | 3,000 | New, late purchase |

After batch 1, each day has one purchase. Batch 2 adds only C. The expected report has two purchases worth 15,000 KZT on 26 November and one worth 8,000 KZT on 27 November. Replaying batch 2 leaves both daily results intact.

### Identity and time assumptions

An ID refers to one immutable reporting fact. The importer rejects a repeated ID with a different normalized day or amount. Two purchases of equal value remain distinct if their IDs differ. A timestamp such as 2026-11-27T01:15:00+05:00 belongs to 26 November in UTC. The UTC convention makes day assignment reproducible for every input timezone.


## Reporting algorithms and correctness

### Full reconstruction

For each refresh, create an empty set of IDs and an empty daily report. Visit every received delivery, omit already-seen IDs and add the first occurrence to the appropriate day. The construction depends only on the history prefix presented for that refresh.

### Incremental maintenance

Keep the ID set and daily report between batches. Apply only the incoming records. Let N denote deliveries received so far, B the newest batch size, U the distinct purchase IDs and D the represented days.

```
for event in incoming_batch:
    if event.id is already in seen:
        continue
    add event.id to seen
    totals[event.utc_day].purchases += 1
    totals[event.utc_day].revenue += event.amount
```

| Property | Full rebuild | Incremental |
| --- | --- | --- |
| Expected work per refresh | O(N) | O(B) |
| Working state at refresh | O(U + D) temporary | O(U + D) carried forward |
| Rows for equally sized batches 1 through k | B × k × (k + 1) / 2 | B × k |

### Invariant and proof

After each prefix, the ID set contains every unique ID in that prefix. For every day, its count equals the number of those IDs assigned to it, and its revenue equals their sum. Empty state satisfies the invariant. Processing a repeat preserves it, since the ID already contributes to exactly one day. A new ID increases the count by one and adds its amount on its UTC day, establishing the invariant for the next prefix.

Induction over deliveries establishes the invariant at every batch boundary. Applying it to a complete prefix gives the same report as rebuilding that prefix. Hash-based sets and dictionaries give the expected lookup cost used in the table. File parsing, sorting output for display, and the user's browser lie outside the update bound.


## Experimental design and verification

The comparisons hold the sequence of deliveries constant across algorithms. Timing, operation counts and correctness answer different questions.

### Workloads

The history-scaling cases warm the incremental state with 1,000, 10,000 or 100,000 deliveries before a 100-row update. A separate batching experiment changes the number of refreshes over the same stream. Additional workloads vary the chance of replaying an ID or assigning an earlier purchase day to a newly generated event.

### Timing protocol

The runner creates synthetic inputs with seed 2026 before timing. It alternates the method order across five trials and reports median total update time using perf_counter_ns. The host ran 64-bit CPython 3.9.12 on Windows with 16 logical CPUs. A warm history seeds incremental state before timing. A full refresh still visits this history. Input generation, CSV parsing, validation and rendering take place outside the measured update work.

### Independent checks

The four-row example supplies a hand-calculated answer. An independent SQLite reference stores one row per ID with a primary key, then groups the accepted rows by day and computes COUNT and SUM. Both Python methods matched it at all 154 measured batch boundaries in 10 scenarios. Equality of grand totals alone would miss a bug that credits a late purchase to the wrong date. Replaying a full batch also tests idempotence.

### Work and memory

The runner derives visits by summing the actual prefix or batch lengths. These counts depend on batch boundaries, so a comparison transfers across machines more readily than a wall-clock ratio. In separate runs, tracemalloc records the peak for a full rebuild of the final history, and the memory retained by incremental state after the last update. Preallocated inputs and memory outside the Python tracer are excluded.

experiments.py defines the workloads. The recorded evidence is in results/summary.csv, results/trials.csv and results/environment.json.


## Measured performance

Table 1 compares the next 100 deliveries after three different history lengths. The baseline visits every row available at the refresh. The incremental method visits exactly 100 records in each case.

| Prior rows | Rebuild (ms) | Incremental (ms) | Time ratio |
| --- | --- | --- | --- |
| 1,000 | 1.018 | 0.092 | 11.0× |
| 10,000 | 7.043 | 0.058 | 120.8× |
| 100,000 | 73.413 | 0.073 | 1,001.5× |

Table 1. Median update times from the recorded run. Time ratio equals rebuild time divided by incremental time.

![Update timing by prior history](../results/history_scaling.png)

Figure 1. Generated from the history-scaling measurements in results/summary.csv.

### Work saved at the largest history

The last update read 100,100 rows under reconstruction and 100 rows incrementally. The baseline peak reached 6,176.2 KiB during its traced run. Incremental processing retained 4,130.0 KiB after the update. Peak temporary demand and persistent state answer different capacity questions.

### Batch boundaries

Across 10,000 delivered rows, changing from a single refresh to 100 raised the rebuild scan from 10,000 to 505,000 visits. The incremental scan still required 10,000 visits. Frequent small batches amplify repeated scans.

### Duplicates and late records

In ten 200-row updates following a 2,000-row history, all four event mixes yielded exact daily results. A 50% target replay rate reduced the incremental median from 1.30 to 0.71 ms. Repeats skip the aggregate update. With 50% target backdating and no duplicates, 2,047 unique purchases landed on earlier days across the full stream.


## Limitations and reproducibility

### Operational boundaries

Exact deduplication requires an identity record for every accepted purchase if arbitrarily late retries remain valid. Dropping old identities would bound memory but could admit a duplicate after expiry. The local application maintains session state in memory. A production service would need durable state and an atomic commit of the identity and its corresponding day total to survive a failure between those operations.

The input contract models immutable, nonnegative purchases in one currency. Refunds and corrections require a policy for new, reversing or versioned events. Store-local accounting days also require an explicit business timezone. A UTC date and a local date may differ near midnight.

### Validity of the evidence

A seeded generator exercises reproducible workloads. It does not model a particular merchant's failure patterns, network delay or disk speed. Measurements describe this local Python implementation. Short update timings can move with scheduling and cache conditions. Repeat runs on the intended host and examine the raw trials before using a speedup for capacity planning.

### Reproduce the run

From the project directory, use the supplied installation and launch instructions. The first command below executes the test suite. The second regenerates the measured tables, environment record and chart under results. The last starts the local interface for the worked example.

```
python -m unittest discover -s tests
python experiments.py run
python -m streamlit run app.py
```

### Conclusion

When input is append-only and a reliable ID survives retries, an incremental report can return the exact same result as reconstruction while examining only the latest batch. The operational cost is the retained identity index and its recovery requirements. Full rebuilding remains a useful independent check on any retained state.
