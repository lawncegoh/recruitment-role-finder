from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Iterable, List, Sequence, Tuple


DEFAULT_INCLUDE_TERMS = [
    "recruit",
    "talent acquisition",
    "talent advisor",
    "talent partner",
]

DEFAULT_EXCLUDE_TERMS = [
    "sourcer",
    "sourcing",
    "sourcing specialist",
    "talent sourcer",
    "talent sourcing",
    "recruiting sourcer",
    "hr business partner",
    "human resources business partner",
    "hrbp",
    "people business partner",
    "people partner",
    "employee relations",
    "compensation",
    "benefits",
    "payroll",
    "people operations",
    "coordinator",
    "recruiting coordinator",
    "recruitment coordinator",
    "talent acquisition coordinator",
]

HIGH_VALUE_SIGNALS = [
    "full-cycle recruiting",
    "full cycle recruiting",
    "end-to-end hiring",
    "own searches end-to-end",
    "own searches",
    "hiring strategy",
    "talent strategy",
    "strategic talent partner",
    "partner with hiring managers",
    "partner closely with senior",
    "senior stakeholders",
    "candidate experience",
    "offer process",
    "offer and close",
    "calibration",
    "market intelligence",
    "technical hiring",
    "gtm hiring",
    "executive hiring",
    "leadership hiring",
    "high-growth",
    "high growth",
    "data-informed",
    "data informed",
]

LOW_VALUE_SIGNALS = [
    "pipeline generation only",
    "source passive candidates only",
    "employee relations",
    "hr policy",
    "benefits administration",
    "payroll",
    "compensation planning",
    "performance management",
]


class HTMLTextExtractor(HTMLParser):
    block_tags = {
        "br",
        "div",
        "p",
        "li",
        "ul",
        "ol",
        "section",
        "article",
        "h1",
        "h2",
        "h3",
        "h4",
        "tr",
    }

    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in self.block_tags:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self.block_tags:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if data:
            self.parts.append(data)

    def text(self) -> str:
        raw = html.unescape(" ".join(self.parts))
        raw = re.sub(r"[ \t\r\f\v]+", " ", raw)
        raw = re.sub(r"\n\s+", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    parser = HTMLTextExtractor()
    parser.feed(value)
    return parser.text()


def normalize(value: str | None) -> str:
    value = html.unescape(value or "").lower()
    value = value.replace("&", " and ")
    value = re.sub(r"[^a-z0-9+/#.\s-]", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def split_terms(value: str | Sequence[str] | None) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_terms = re.split(r"[,;\n]", value)
    else:
        raw_terms = list(value)
    return [normalize(term) for term in raw_terms if normalize(term)]


def contains_any(text: str, terms: Iterable[str]) -> List[str]:
    normalized = normalize(text)
    return [term for term in terms if term and term in normalized]


def title_filter_reason(
    title: str,
    include_terms: Sequence[str],
    exclude_terms: Sequence[str],
) -> Tuple[bool, str, str]:
    title_norm = normalize(title)
    exclude_hits = contains_any(title_norm, exclude_terms)
    if exclude_hits:
        return False, "", "Excluded by title: " + ", ".join(exclude_hits)

    include_hits = contains_any(title_norm, include_terms)
    if include_hits:
        return True, "Matched title: " + ", ".join(include_hits), ""

    return False, "", "No recruit title keyword"


def score_role(
    title: str,
    description: str,
    company_type: str,
    include_terms: Sequence[str],
    exclude_terms: Sequence[str],
) -> Tuple[int, str, str, List[str]]:
    text = f"{title}\n{description}"
    title_ok, include_reason, exclude_reason = title_filter_reason(
        title, include_terms, exclude_terms
    )
    if not title_ok:
        return 0, include_reason, exclude_reason, []

    score = 45
    title_norm = normalize(title)
    if any(term in title_norm for term in ["technical", "gtm", "executive", "leadership"]):
        score += 15
    if any(term in title_norm for term in ["manager", "lead", "principal", "senior"]):
        score += 8
    if any(term in title_norm for term in ["coordinator", "associate", "assistant"]):
        score -= 18

    signal_hits = contains_any(text, HIGH_VALUE_SIGNALS)
    low_hits = contains_any(text, LOW_VALUE_SIGNALS)
    score += min(30, len(signal_hits) * 5)
    score -= min(30, len(low_hits) * 10)

    company_type_norm = normalize(company_type)
    if company_type_norm == "fortune500_ai":
        score += 18
    elif company_type_norm == "ai":
        score += 15
    elif company_type_norm == "fortune500":
        score += 10
    elif company_type_norm == "highgrowthtech":
        score += 8

    score = max(0, min(100, score))
    if signal_hits:
        include_reason = f"{include_reason}; signals: {', '.join(signal_hits[:5])}"
    return score, include_reason, "", signal_hits


def extract_responsibilities(description: str, max_lines: int = 8) -> str:
    if not description:
        return ""

    lines = [line.strip(" -\t") for line in description.splitlines()]
    lines = [line for line in lines if line]
    heading_patterns = [
        "responsibilities",
        "what you will do",
        "what you'll do",
        "in this role",
        "about this role",
        "you will",
        "the role",
    ]

    start_idx = None
    for idx, line in enumerate(lines):
        line_norm = normalize(line)
        if any(pattern in line_norm for pattern in heading_patterns):
            start_idx = idx + 1
            break

    if start_idx is None:
        candidates = [
            line
            for line in lines
            if any(signal in normalize(line) for signal in HIGH_VALUE_SIGNALS)
        ]
        return "\n".join(candidates[:max_lines])

    output: List[str] = []
    for line in lines[start_idx:]:
        line_norm = normalize(line)
        if output and len(line.split()) <= 8 and line.endswith(":"):
            break
        if output and line_norm in {"qualifications", "requirements", "you may be a fit"}:
            break
        if len(line) > 2:
            output.append(line)
        if len(output) >= max_lines:
            break
    return "\n".join(output)


def matches_location(location: str, filters: Sequence[str]) -> bool:
    if not filters:
        return True
    location_norm = normalize(location)
    return any(term in location_norm for term in filters)
