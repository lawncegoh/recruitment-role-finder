from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import requests
from requests import Response

from .html_tools import extract_links
from .models import Company, JobPosting
from .text import (
    contains_any,
    extract_responsibilities,
    normalize,
    score_role,
    strip_html,
    title_filter_reason,
)


@dataclass
class ScrapeOptions:
    include_terms: Sequence[str]
    exclude_terms: Sequence[str]
    fetch_descriptions: bool = True
    max_jobs_per_company: int = 75
    request_timeout: int = 20
    pause_seconds: float = 0.15


class ScrapeError(Exception):
    pass


class HttpClient:
    def __init__(self, timeout: int = 20, pause_seconds: float = 0.15) -> None:
        self.timeout = timeout
        self.pause_seconds = pause_seconds
        self.max_retries = 2
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "Mozilla/5.0",
                "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US",
            }
        )

    def _pause(self) -> None:
        if self.pause_seconds:
            time.sleep(self.pause_seconds)

    def _should_retry(self, response: Response, url: str) -> bool:
        if response.status_code in {408, 409, 425, 429, 500, 502, 503, 504}:
            return True
        if (
            response.status_code == 400
            and "workdayjobs.com/wday/cxs/" in url
            and "HTTP_400" in response.text[:500]
        ):
            return True
        return False

    def _request(self, method: str, url: str, **kwargs) -> Response:
        last_response: Response | None = None
        for attempt in range(self.max_retries + 1):
            self._pause()
            response = self.session.request(method, url, timeout=self.timeout, **kwargs)
            last_response = response
            if not self._should_retry(response, url) or attempt == self.max_retries:
                response.raise_for_status()
                return response
            time.sleep(0.75 * (attempt + 1))
        assert last_response is not None
        last_response.raise_for_status()
        return last_response

    def get_text(self, url: str) -> str:
        return self._request("GET", url).text

    def get_json(self, url: str) -> Dict:
        return self._request("GET", url).json()

    def post_json(self, url: str, payload: Dict) -> Dict:
        return self._request("POST", url, json=payload).json()


def _ai_company_score(company_type: str) -> int:
    company_type_norm = normalize(company_type)
    if company_type_norm == "fortune500_ai":
        return 100
    if company_type_norm == "ai":
        return 95
    if company_type_norm == "highgrowthtech":
        return 78
    if company_type_norm == "fortune500":
        return 70
    return 50


def _finalize_job(
    job: JobPosting,
    options: ScrapeOptions,
    include_if_title_matches: bool = True,
) -> Optional[JobPosting]:
    if include_if_title_matches:
        title_ok, include_reason, exclude_reason = title_filter_reason(
            job.title, options.include_terms, options.exclude_terms
        )
        if not title_ok:
            job.exclude_reason = exclude_reason
            return None
        job.include_reason = include_reason

    score, include_reason, exclude_reason, _signals = score_role(
        job.title,
        job.description_text,
        job.company_type,
        options.include_terms,
        options.exclude_terms,
    )
    if exclude_reason:
        job.exclude_reason = exclude_reason
        return None
    job.role_score = score
    job.include_reason = include_reason or job.include_reason
    job.ai_company_score = _ai_company_score(job.company_type)
    job.responsibilities = extract_responsibilities(job.description_text)
    return job


def _candidate_title(title: str, options: ScrapeOptions) -> bool:
    ok, _, _ = title_filter_reason(title, options.include_terms, options.exclude_terms)
    return ok


def parse_ashby_app_data(html: str) -> Dict:
    marker = "window.__appData"
    marker_idx = html.find(marker)
    if marker_idx < 0:
        raise ScrapeError("Ashby app data was not found")
    start_idx = html.find("{", marker_idx)
    if start_idx < 0:
        raise ScrapeError("Ashby app data JSON start was not found")
    data, _ = json.JSONDecoder().raw_decode(html[start_idx:])
    return data


def scrape_ashby(company: Company, options: ScrapeOptions, client: HttpClient) -> List[JobPosting]:
    if not company.board_token:
        raise ScrapeError("Missing Ashby board token")
    board_url = company.careers_url or f"https://jobs.ashbyhq.com/{company.board_token}"
    board_html = client.get_text(board_url)
    app_data = parse_ashby_app_data(board_html)
    job_board = app_data.get("jobBoard") or {}
    postings = job_board.get("jobPostings") or []

    jobs: List[JobPosting] = []
    for posting in postings:
        if len(jobs) >= options.max_jobs_per_company:
            break
        title = posting.get("title") or ""
        if not _candidate_title(title, options):
            continue
        posting_id = posting.get("id") or ""
        job_url = f"https://jobs.ashbyhq.com/{company.board_token}/{posting_id}" if posting_id else board_url
        description = ""
        if options.fetch_descriptions and posting_id:
            try:
                detail_html = client.get_text(job_url)
                detail_data = parse_ashby_app_data(detail_html)
                detail = detail_data.get("posting") or {}
                description = detail.get("descriptionPlainText") or strip_html(
                    detail.get("descriptionHtml")
                )
            except Exception as exc:
                description = f"[description fetch failed: {exc}]"

        job = JobPosting(
            company=company.name,
            company_type=company.company_type,
            title=title,
            location=posting.get("locationName") or "",
            remote_status=posting.get("workplaceType") or "",
            department=posting.get("departmentName") or posting.get("teamName") or "",
            job_url=job_url,
            ats_source="ashby",
            posted_date=posting.get("publishedDate") or "",
            employment_type=posting.get("employmentType") or "",
            description_text=description,
        )
        finalized = _finalize_job(job, options)
        if finalized:
            jobs.append(finalized)
    return jobs


def scrape_greenhouse(company: Company, options: ScrapeOptions, client: HttpClient) -> List[JobPosting]:
    if not company.board_token:
        raise ScrapeError("Missing Greenhouse board token")
    url = f"https://boards-api.greenhouse.io/v1/boards/{company.board_token}/jobs?content=true"
    data = client.get_json(url)
    postings = data.get("jobs") or []
    jobs: List[JobPosting] = []

    for posting in postings:
        if len(jobs) >= options.max_jobs_per_company:
            break
        title = posting.get("title") or ""
        if not _candidate_title(title, options):
            continue
        departments = posting.get("departments") or []
        offices = posting.get("offices") or []
        location = (posting.get("location") or {}).get("name") or ""
        if not location and offices:
            location = ", ".join(office.get("name", "") for office in offices if office.get("name"))

        description = ""
        if options.fetch_descriptions:
            description = strip_html(posting.get("content") or "")

        job = JobPosting(
            company=company.name,
            company_type=company.company_type,
            title=title,
            location=location,
            department=", ".join(
                department.get("name", "") for department in departments if department.get("name")
            ),
            job_url=posting.get("absolute_url") or "",
            ats_source="greenhouse",
            posted_date=posting.get("updated_at") or "",
            description_text=description,
        )
        finalized = _finalize_job(job, options)
        if finalized:
            jobs.append(finalized)
    return jobs


def scrape_lever(company: Company, options: ScrapeOptions, client: HttpClient) -> List[JobPosting]:
    if not company.board_token:
        raise ScrapeError("Missing Lever board token")
    url = f"https://api.lever.co/v0/postings/{company.board_token}?mode=json"
    postings = client.get_json(url)
    if not isinstance(postings, list):
        raise ScrapeError("Unexpected Lever response")

    jobs: List[JobPosting] = []
    for posting in postings:
        if len(jobs) >= options.max_jobs_per_company:
            break
        title = posting.get("text") or ""
        if not _candidate_title(title, options):
            continue
        categories = posting.get("categories") or {}
        lists = posting.get("lists") or []
        list_text = "\n".join(
            f"{item.get('text', '')}\n{item.get('content', '')}"
            for item in lists
            if isinstance(item, dict)
        )
        description = ""
        if options.fetch_descriptions:
            description = "\n".join(
                [
                    posting.get("descriptionPlain") or strip_html(posting.get("description")),
                    strip_html(list_text),
                    posting.get("additionalPlain") or strip_html(posting.get("additional")),
                ]
            ).strip()

        created_at = posting.get("createdAt")
        posted_date = str(created_at) if created_at else ""
        job = JobPosting(
            company=company.name,
            company_type=company.company_type,
            title=title,
            location=categories.get("location") or "",
            remote_status=categories.get("commitment") or "",
            department=categories.get("team") or "",
            job_url=posting.get("hostedUrl") or posting.get("applyUrl") or "",
            ats_source="lever",
            posted_date=posted_date,
            description_text=description,
        )
        finalized = _finalize_job(job, options)
        if finalized:
            jobs.append(finalized)
    return jobs


def scrape_smartrecruiters(
    company: Company,
    options: ScrapeOptions,
    client: HttpClient,
) -> List[JobPosting]:
    if not company.board_token:
        raise ScrapeError("Missing SmartRecruiters company identifier")

    jobs: List[JobPosting] = []
    seen_ids = set()
    search_terms = list(dict.fromkeys(["recruit", "talent acquisition", *options.include_terms]))

    for search_text in search_terms:
        offset = 0
        while len(jobs) < options.max_jobs_per_company:
            url = (
                "https://api.smartrecruiters.com/v1/companies/"
                f"{company.board_token}/postings?limit=100&offset={offset}&q={search_text}"
            )
            data = client.get_json(url)
            postings = data.get("content") or []
            if not postings:
                break

            for posting in postings:
                if len(jobs) >= options.max_jobs_per_company:
                    break
                posting_id = posting.get("id") or posting.get("uuid")
                if posting_id in seen_ids:
                    continue
                seen_ids.add(posting_id)

                title = posting.get("name") or ""
                if not _candidate_title(title, options):
                    continue

                location_data = posting.get("location") or {}
                location = location_data.get("fullLocation") or ", ".join(
                    part
                    for part in [
                        location_data.get("city"),
                        location_data.get("region"),
                        location_data.get("country"),
                    ]
                    if part
                )
                remote_status = ""
                if location_data.get("remote"):
                    remote_status = "Remote"
                elif location_data.get("hybrid"):
                    remote_status = "Hybrid"

                description = ""
                detail = posting
                if options.fetch_descriptions and posting.get("ref"):
                    try:
                        detail = client.get_json(posting["ref"])
                        sections = ((detail.get("jobAd") or {}).get("sections") or {})
                        description = strip_html(
                            "\n".join(
                                str(sections.get(key) or "")
                                for key in [
                                    "companyDescription",
                                    "jobDescription",
                                    "qualifications",
                                    "additionalInformation",
                                ]
                            )
                        )
                    except Exception as exc:
                        description = f"[description fetch failed: {exc}]"

                department = (detail.get("department") or posting.get("department") or {}).get("label") or ""
                employment = (
                    (detail.get("typeOfEmployment") or posting.get("typeOfEmployment") or {}).get("label")
                    or ""
                )
                job = JobPosting(
                    company=company.name,
                    company_type=company.company_type,
                    title=title,
                    location=location,
                    remote_status=remote_status,
                    department=department,
                    job_url=detail.get("postingUrl") or posting.get("postingUrl") or company.careers_url,
                    ats_source="smartrecruiters",
                    posted_date=posting.get("releasedDate") or "",
                    employment_type=employment,
                    description_text=description,
                )
                finalized = _finalize_job(job, options)
                if finalized:
                    jobs.append(finalized)

            offset += len(postings)
            total = int(data.get("totalFound") or 0)
            if offset >= total:
                break

    return jobs


def _workday_host(company: Company) -> str:
    if not company.careers_url:
        raise ScrapeError("Missing Workday careers URL")
    parsed = urlparse(company.careers_url)
    if not parsed.scheme or not parsed.netloc:
        raise ScrapeError("Invalid Workday careers URL")
    return f"{parsed.scheme}://{parsed.netloc}"


def _workday_detail_url(company: Company, external_path: str) -> str:
    host = _workday_host(company)
    return f"{host}/wday/cxs/{company.workday_tenant}/{company.workday_site}{external_path}"


def _workday_public_url(company: Company, external_path: str) -> str:
    host = _workday_host(company)
    return f"{host}/en-US/{company.workday_site}{external_path}"


def scrape_workday(company: Company, options: ScrapeOptions, client: HttpClient) -> List[JobPosting]:
    if not company.workday_tenant or not company.workday_site:
        raise ScrapeError("Missing Workday tenant or site")

    host = _workday_host(company)
    search_url = f"{host}/wday/cxs/{company.workday_tenant}/{company.workday_site}/jobs"
    search_terms = ["recruit", "talent acquisition"]
    seen_paths = set()
    raw_postings: List[Dict] = []

    for search_text in search_terms:
        offset = 0
        while len(raw_postings) < options.max_jobs_per_company:
            payload = {
                "appliedFacets": {},
                "limit": min(20, options.max_jobs_per_company),
                "offset": offset,
                "searchText": search_text,
            }
            data = client.post_json(search_url, payload)
            batch = data.get("jobPostings") or []
            if not batch:
                break
            for posting in batch:
                path = posting.get("externalPath")
                if path and path not in seen_paths:
                    seen_paths.add(path)
                    raw_postings.append(posting)
            offset += len(batch)
            if offset >= int(data.get("total") or 0):
                break

    jobs: List[JobPosting] = []
    for posting in raw_postings:
        if len(jobs) >= options.max_jobs_per_company:
            break
        title = posting.get("title") or ""
        if not _candidate_title(title, options):
            continue
        external_path = posting.get("externalPath") or ""
        description = ""
        location = posting.get("locationsText") or ""
        posted_date = posting.get("postedOn") or ""
        employment_type = ""
        if options.fetch_descriptions and external_path:
            try:
                detail = client.get_json(_workday_detail_url(company, external_path))
                info = detail.get("jobPostingInfo") or {}
                description = strip_html(info.get("jobDescription") or "")
                location = info.get("location") or location
                posted_date = info.get("postedOn") or posted_date
                employment_type = info.get("timeType") or ""
            except Exception as exc:
                description = f"[description fetch failed: {exc}]"

        job = JobPosting(
            company=company.name,
            company_type=company.company_type,
            title=title,
            location=location,
            job_url=_workday_public_url(company, external_path) if external_path else company.careers_url,
            ats_source="workday",
            posted_date=posted_date,
            employment_type=employment_type,
            description_text=description,
        )
        finalized = _finalize_job(job, options)
        if finalized:
            jobs.append(finalized)
    return jobs


def _link_looks_like_job(link_text: str, href: str, options: ScrapeOptions) -> bool:
    combined = f"{link_text} {href}"
    if contains_any(combined, options.exclude_terms):
        return False
    if contains_any(combined, options.include_terms):
        return True
    return False


def _guess_title_from_link(text: str, href: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text.split()) >= 2 and len(text) <= 120:
        return text
    slug = urlparse(href).path.rstrip("/").split("/")[-1]
    slug = re.sub(r"[-_]+", " ", slug)
    slug = re.sub(r"\b\d{4,}\b", "", slug)
    return slug.title().strip()


def scrape_generic(company: Company, options: ScrapeOptions, client: HttpClient) -> List[JobPosting]:
    if not company.careers_url:
        raise ScrapeError("Missing careers URL")
    try:
        html = client.get_text(company.careers_url)
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code in {401, 403}:
            return []
        raise
    links = extract_links(html, company.careers_url)
    jobs: List[JobPosting] = []
    seen_urls = set()

    for link in links:
        if len(jobs) >= options.max_jobs_per_company:
            break
        if link.href in seen_urls:
            continue
        if not _link_looks_like_job(link.text, link.href, options):
            continue
        seen_urls.add(link.href)
        title = _guess_title_from_link(link.text, link.href)
        if not _candidate_title(title, options):
            continue
        description = ""
        if options.fetch_descriptions:
            try:
                description = strip_html(client.get_text(link.href))
            except Exception as exc:
                description = f"[description fetch failed: {exc}]"
        job = JobPosting(
            company=company.name,
            company_type=company.company_type,
            title=title,
            job_url=link.href,
            ats_source="generic",
            description_text=description,
        )
        finalized = _finalize_job(job, options)
        if finalized:
            jobs.append(finalized)

    return jobs


def scrape_company(company: Company, options: ScrapeOptions) -> Tuple[List[JobPosting], Optional[str]]:
    client = HttpClient(timeout=options.request_timeout, pause_seconds=options.pause_seconds)
    try:
        if company.ats == "ashby":
            return scrape_ashby(company, options, client), None
        if company.ats == "greenhouse":
            return scrape_greenhouse(company, options, client), None
        if company.ats == "lever":
            return scrape_lever(company, options, client), None
        if company.ats == "smartrecruiters":
            return scrape_smartrecruiters(company, options, client), None
        if company.ats == "workday":
            return scrape_workday(company, options, client), None
        return scrape_generic(company, options, client), None
    except Exception as exc:
        return [], f"{company.name}: {exc}"
