from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

import pandas as pd

from .adapters import ScrapeOptions, scrape_company
from .models import Company, JobPosting
from .text import (
    DEFAULT_EXCLUDE_TERMS,
    DEFAULT_INCLUDE_TERMS,
    matches_location,
    split_terms,
)


DEFAULT_COMPANIES_PATH = Path(__file__).resolve().parent.parent / "data" / "target_companies.csv"


def load_companies(path: str | Path = DEFAULT_COMPANIES_PATH) -> List[Company]:
    with open(path, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        return [Company.from_dict(row) for row in reader if row.get("name")]


def companies_to_frame(companies: Sequence[Company]) -> pd.DataFrame:
    return pd.DataFrame([company.__dict__ for company in companies])


def frame_to_companies(frame: pd.DataFrame) -> List[Company]:
    frame = frame.fillna("")
    return [Company.from_dict(row.to_dict()) for _, row in frame.iterrows() if row.get("name")]


def dedupe_jobs(jobs: Iterable[JobPosting]) -> List[JobPosting]:
    seen = set()
    output: List[JobPosting] = []
    for job in jobs:
        key = (
            job.company.strip().lower(),
            job.title.strip().lower(),
            job.location.strip().lower(),
            job.job_url.strip().lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        output.append(job)
    return output


def run_scrape(
    companies: Sequence[Company],
    include_terms: str | Sequence[str] | None = None,
    exclude_terms: str | Sequence[str] | None = None,
    location_filter: str | Sequence[str] | None = None,
    min_score: int = 0,
    fetch_descriptions: bool = True,
    max_jobs_per_company: int = 75,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    include = split_terms(include_terms) or DEFAULT_INCLUDE_TERMS
    exclude = split_terms(exclude_terms) or DEFAULT_EXCLUDE_TERMS
    locations = split_terms(location_filter)

    options = ScrapeOptions(
        include_terms=include,
        exclude_terms=exclude,
        fetch_descriptions=fetch_descriptions,
        max_jobs_per_company=max_jobs_per_company,
    )

    all_jobs: List[JobPosting] = []
    errors: List[Dict[str, str]] = []

    for company in companies:
        jobs, error = scrape_company(company, options)
        if error:
            errors.append({"company": company.name, "ats": company.ats, "error": error})
        all_jobs.extend(jobs)

    deduped = dedupe_jobs(all_jobs)
    rows = []
    for job in deduped:
        if job.role_score < min_score:
            continue
        if not matches_location(f"{job.location} {job.remote_status}", locations):
            continue
        rows.append(job.as_dict())

    df = pd.DataFrame(rows)
    if not df.empty:
        sort_cols = ["role_score", "ai_company_score", "company", "title"]
        df = df.sort_values(sort_cols, ascending=[False, False, True, True])

    errors_df = pd.DataFrame(errors)
    return df, errors_df
