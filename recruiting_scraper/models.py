from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict


@dataclass
class Company:
    name: str
    company_type: str
    ats: str
    board_token: str = ""
    careers_url: str = ""
    workday_tenant: str = ""
    workday_site: str = ""
    notes: str = ""

    @classmethod
    def from_dict(cls, row: Dict[str, str]) -> "Company":
        return cls(
            name=(row.get("name") or "").strip(),
            company_type=(row.get("company_type") or "").strip(),
            ats=(row.get("ats") or "generic").strip().lower(),
            board_token=(row.get("board_token") or "").strip(),
            careers_url=(row.get("careers_url") or "").strip(),
            workday_tenant=(row.get("workday_tenant") or "").strip(),
            workday_site=(row.get("workday_site") or "").strip(),
            notes=(row.get("notes") or "").strip(),
        )


@dataclass
class JobPosting:
    company: str
    company_type: str
    title: str
    location: str = ""
    remote_status: str = ""
    department: str = ""
    job_url: str = ""
    ats_source: str = ""
    posted_date: str = ""
    employment_type: str = ""
    description_text: str = ""
    responsibilities: str = ""
    include_reason: str = ""
    exclude_reason: str = ""
    role_score: int = 0
    ai_company_score: int = 0
    scrape_status: str = "ok"
    extra: Dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        data: Dict[str, object] = {
            "company": self.company,
            "company_type": self.company_type,
            "title": self.title,
            "location": self.location,
            "remote_status": self.remote_status,
            "department": self.department,
            "job_url": self.job_url,
            "ats_source": self.ats_source,
            "posted_date": self.posted_date,
            "employment_type": self.employment_type,
            "description_text": self.description_text,
            "responsibilities": self.responsibilities,
            "include_reason": self.include_reason,
            "exclude_reason": self.exclude_reason,
            "role_score": self.role_score,
            "ai_company_score": self.ai_company_score,
            "scrape_status": self.scrape_status,
        }
        data.update(self.extra)
        return data

