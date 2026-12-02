import csv
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter_ns
from typing import Dict, List, Optional

import streamlit as st

from sales.core import Daily, Event, IncrementalReport, rebuild
from sales.data import load_batches


DEMO = Path(__file__).resolve().parent / "data" / "demo.csv"
DISPLAY_LIMIT = 100


@dataclass
class Update:
    batch_number: int
    batch: List[Event]
    replay: bool
    unique_added: int
    full_ns: int
    incremental_ns: int


@dataclass
class Session:
    batches: List[List[Event]]
    history: List[Event] = field(default_factory=list)
    full: Dict[str, Daily] = field(default_factory=dict)
    incremental: IncrementalReport = field(default_factory=IncrementalReport)
    cursor: int = 0
    unique_count: int = 0
    last: Optional[Update] = None

    def process(self, replay=False):
        index = self.cursor - 1 if replay else self.cursor
        batch = self.batches[index]
        self.history.extend(batch)
        start = perf_counter_ns()
        self.full = rebuild(self.history)
        full_ns = perf_counter_ns() - start
        start = perf_counter_ns()
        self.incremental.apply(batch)
        incremental_ns = perf_counter_ns() - start
        total = sum(day.purchases for day in self.incremental.totals.values())
        self.last = Update(
            index + 1, batch, replay, total - self.unique_count, full_ns, incremental_ns
        )
        self.unique_count = total
        if not replay:
            self.cursor += 1


def reset(batches, preload):
    session = Session(batches)
    if preload and batches:
        session.process()
    st.session_state.report = session


def render_source():
    with st.sidebar:
        st.header("Event source")
        source = st.radio(
            "Dataset", ["Store demo", "Upload CSV"], label_visibility="collapsed"
        )
        demo_mode = source == "Store demo"
        try:
            demo_bytes = DEMO.read_bytes()
            st.download_button(
                "Download example CSV", demo_bytes, file_name="demo.csv", mime="text/csv"
            )
            if demo_mode:
                st.caption("Two batches with a duplicate delivery and a late purchase.")
                data = demo_bytes
                key = ("demo",)
            else:
                uploaded = st.file_uploader("Choose a CSV file", type=["csv"])
                st.caption("Use the example file for the column names and batch format.")
                if uploaded is None:
                    st.info("Choose a CSV file to start a report.")
                    st.stop()
                key = ("upload", uploaded.file_id)
                data = uploaded.getvalue()
            if key != st.session_state.get("source_key"):
                batches = load_batches(data.decode("utf-8-sig"))
                if not batches:
                    raise ValueError("The CSV contains no purchase deliveries.")
                reset(batches, preload=demo_mode)
                st.session_state.source_key = key
        except (OSError, UnicodeError, ValueError, csv.Error) as exc:
            st.error(f"Could not load the dataset. {exc}")
            st.stop()
    return demo_mode


def controls(session, demo_mode):
    next_col, replay_col, reset_col = st.columns([1.2, 1.2, 1])
    next_col.button(
        "Process next batch", key="next_batch", type="primary", use_container_width=True,
        disabled=session.cursor >= len(session.batches), on_click=session.process,
    )
    replay_col.button(
        "Replay last batch", key="replay_batch", use_container_width=True,
        disabled=session.cursor == 0, on_click=session.process, kwargs={"replay": True},
        help="Deliver the same purchase records again.",
    )
    reset_col.button(
        "Reset report", key="reset_report", use_container_width=True,
        on_click=reset, args=(session.batches, demo_mode),
        help="Return this dataset to its opening state.",
    )


def report_tables(session):
    deliveries, totals = st.columns([1, 1], gap="large")
    with deliveries:
        st.subheader("Latest deliveries")
        if session.last:
            update = session.last
            action = "Replayed" if update.replay else "Processed"
            duplicates = len(update.batch) - update.unique_added
            new_label = "new purchase" if update.unique_added == 1 else "new purchases"
            repeat_label = "duplicate" if duplicates == 1 else "duplicates"
            st.caption(
                f"{action} batch {update.batch_number} of {len(session.batches)}"
                f" · {update.unique_added:,} {new_label} · {duplicates:,} {repeat_label}"
            )
            st.dataframe(
                [{"Purchase ID": e.event_id, "Day (UTC)": e.day,
                  "Amount (KZT)": f"{e.amount_kzt:,}"} for e in update.batch[:DISPLAY_LIMIT]],
                use_container_width=True, hide_index=True,
            )
            if len(update.batch) > DISPLAY_LIMIT:
                st.caption(f"Showing the first {DISPLAY_LIMIT} of {len(update.batch):,} deliveries.")
        else:
            st.caption("Process the first batch to see its deliveries.")
    with totals:
        st.subheader("Daily report")
        st.caption("Purchases grouped by the UTC day when the sale occurred.")
        if session.incremental.totals:
            st.dataframe(
                [{"Day (UTC)": day, "Purchases": value.purchases,
                  "Revenue (KZT)": f"{value.revenue_kzt:,}"}
                 for day, value in sorted(session.incremental.totals.items())],
                use_container_width=True, hide_index=True,
            )
        else:
            st.caption("Daily totals appear after the first purchase.")


def comparison(session):
    st.subheader("Algorithm comparison")
    update = session.last
    if update is None:
        st.caption("Process a batch to compare the two methods.")
        return
    if session.full == session.incremental.totals:
        st.success("Both methods agree on purchase counts and revenue for every UTC day.")
    else:
        st.error("The two reports differ. Review their daily totals.")
        st.dataframe(
            [{"Day (UTC)": day, "Full rebuild purchases": value.purchases,
              "Full rebuild revenue (KZT)": f"{value.revenue_kzt:,}"}
             for day, value in sorted(session.full.items())],
            hide_index=True, use_container_width=True,
        )
    st.dataframe(
        [
            {"Method": "Full rebuild", "Records scanned": len(session.history),
             "Update time (µs)": round(update.full_ns / 1000, 2)},
            {"Method": "Incremental update", "Records scanned": len(update.batch),
             "Update time (µs)": round(update.incremental_ns / 1000, 2)},
        ],
        column_config={"Update time (µs)": st.column_config.NumberColumn(format="%.2f")},
        use_container_width=True, hide_index=True,
    )
    st.caption(
        "Times measure the last calculation in memory. Use the repeated benchmark "
        "in the project results folder for performance analysis."
    )


def main():
    st.set_page_config(page_title="Sales Report Lab", page_icon="📊", layout="wide")
    st.markdown(
        """<style>
          .block-container {max-width: 78rem; padding-top: 3.2rem;}
          h1, h2, h3 {letter-spacing: -.035em;}
          [data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
          @media (max-width: 740px) {
            .block-container {padding-top: 2.8rem;}
          }
        </style>""", unsafe_allow_html=True
    )
    st.title("Sales Report Lab")
    st.write("Compare two ways to update daily revenue when purchases arrive late or more than once.")
    demo_mode = render_source()
    session = st.session_state.report
    revenue = sum(value.revenue_kzt for value in session.incremental.totals.values())
    processed, purchases, amount = st.columns(3)
    processed.metric("Batches processed", f"{session.cursor} / {len(session.batches)}")
    purchases.metric("Unique purchases", f"{session.unique_count:,}")
    amount.metric("Revenue (KZT)", f"{revenue:,}")
    controls(session, demo_mode)
    if demo_mode and session.cursor == 1 and session.last and not session.last.replay:
        st.caption("The first batch is loaded. Process the next batch to deliver a duplicate and a late sale.")
    elif session.cursor == len(session.batches):
        st.caption("All batches are processed. Replay the last batch to test duplicate handling.")
    st.divider()
    report_tables(session)
    st.divider()
    comparison(session)


if __name__ == "__main__":
    main()
