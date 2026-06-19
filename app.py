from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from recruiting_scraper.pipeline import (
    companies_to_frame,
    frame_to_companies,
    load_companies,
    run_scrape,
)
from recruiting_scraper.text import DEFAULT_EXCLUDE_TERMS, DEFAULT_INCLUDE_TERMS

DEFAULT_MIN_SCORE = 0
DEFAULT_MAX_JOBS_PER_COMPANY = 100

st.set_page_config(
    page_title="Recruiting Role Finder",
    page_icon="",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def get_default_companies() -> pd.DataFrame:
    return companies_to_frame(load_companies())


def to_json_download(df: pd.DataFrame) -> str:
    return df.to_json(orient="records", indent=2, force_ascii=False)


def main() -> None:
    st.title("Recruiting Role Finder")
    st.caption(
        "Find full-cycle and strategic recruiting roles while excluding sourcer and HR business partner roles."
    )

    companies_frame = get_default_companies().fillna("")

    with st.sidebar:
        st.header("Search")
        st.caption(
            f"Searching {len(companies_frame)} built-in targets across major AI, Fortune 500, and high-growth tech companies."
        )
        location_filter = st.text_input(
            "Location contains",
            value="Singapore, Remote",
            placeholder="Singapore, APAC, Remote",
            help="Comma-separated. Leave blank for all locations.",
            key="location_filter_v3",
        )
        fetch_descriptions = st.checkbox(
            "Fetch job descriptions",
            value=True,
            help="Slower, but improves scoring and extracts responsibilities.",
        )

        with st.expander("Keyword rules"):
            include_terms = st.text_area(
                "Include title terms",
                value="\n".join(DEFAULT_INCLUDE_TERMS),
                height=180,
            )
            exclude_terms = st.text_area(
                "Exclude title terms",
                value="\n".join(DEFAULT_EXCLUDE_TERMS),
                height=180,
                key="exclude_terms_v2",
            )

        run_button = st.button("Run scraper", type="primary", use_container_width=True)

    with st.expander("Target companies", expanded=False):
        st.dataframe(
            companies_frame[["name", "ats", "careers_url", "notes"]],
            use_container_width=True,
            hide_index=True,
        )

    if not run_button:
        st.info("Click Run scraper to search the built-in company list.")
        preview_cols = st.columns(3)
        preview_cols[0].metric("Target companies", len(companies_frame))
        preview_cols[1].metric(
            "Structured ATS sources",
            int(companies_frame["ats"].isin(["ashby", "greenhouse", "lever", "workday"]).sum()),
        )
        preview_cols[2].metric("Generic career searches", int((companies_frame["ats"] == "generic").sum()))
        return

    companies = frame_to_companies(companies_frame)
    if not companies:
        st.warning("No companies selected.")
        return

    with st.spinner("Scraping company career pages..."):
        results_df, errors_df = run_scrape(
            companies=companies,
            include_terms=include_terms,
            exclude_terms=exclude_terms,
            location_filter=location_filter,
            min_score=DEFAULT_MIN_SCORE,
            fetch_descriptions=fetch_descriptions,
            max_jobs_per_company=DEFAULT_MAX_JOBS_PER_COMPANY,
        )

    st.subheader("Results")
    metric_cols = st.columns(4)
    metric_cols[0].metric("Roles found", len(results_df))
    metric_cols[1].metric(
        "Companies with matches",
        0 if results_df.empty else results_df["company"].nunique(),
    )
    metric_cols[2].metric("Companies scraped", len(companies))
    metric_cols[3].metric("Errors", len(errors_df))

    if results_df.empty:
        st.warning("No matching roles found with the current filters.")
    else:
        visible_cols = [
            "company",
            "title",
            "location",
            "remote_status",
            "department",
            "posted_date",
            "job_url",
            "include_reason",
        ]
        visible_cols = [column for column in visible_cols if column in results_df.columns]
        st.dataframe(
            results_df[visible_cols],
            use_container_width=True,
            hide_index=True,
            column_config={
                "job_url": st.column_config.LinkColumn("job_url"),
            },
        )

        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        st.download_button(
            "Download CSV",
            data=results_df.to_csv(index=False),
            file_name=f"recruiting_roles_{stamp}.csv",
            mime="text/csv",
        )
        st.download_button(
            "Download JSON",
            data=to_json_download(results_df),
            file_name=f"recruiting_roles_{stamp}.json",
            mime="application/json",
        )

        st.subheader("Role details")
        for _, row in results_df.head(25).iterrows():
            label = f"{row.get('company', '')}: {row.get('title', '')}"
            with st.expander(label):
                st.write(f"**Location:** {row.get('location', '') or 'Unknown'}")
                st.write(f"**URL:** {row.get('job_url', '')}")
                if row.get("responsibilities"):
                    st.text(row.get("responsibilities"))
                elif row.get("description_text"):
                    st.text(str(row.get("description_text"))[:2000])

    if not errors_df.empty:
        st.subheader("Scrape errors")
        st.dataframe(errors_df, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
