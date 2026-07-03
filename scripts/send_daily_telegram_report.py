from __future__ import annotations

import os
import sys
import textwrap
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from recruiting_scraper.pipeline import load_companies, run_scrape  # noqa: E402

COMPARE_COLUMNS = ["company", "title", "location", "remote_status", "job_url"]


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def font(path: str, size: int):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def make_report_image(
    rows: List[Dict[str, str]],
    total_roles: int,
    company_count: int,
    errors: int,
    new_count: int,
    removed_rows: List[Dict[str, str]],
    has_yesterday: bool,
) -> Path:
    out_dir = ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    png_path = out_dir / f"recruiting_jobs_{stamp}.png"

    font_title = font("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
    font_sub = font("/System/Library/Fonts/Supplemental/Arial.ttf", 20)
    font_header = font("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 18)
    font_cell = font("/System/Library/Fonts/Supplemental/Arial.ttf", 17)
    font_cell_bold = font("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 17)
    font_small = font("/System/Library/Fonts/Supplemental/Arial.ttf", 14)

    width = 1700
    margin = 42
    line_h = 23
    header_h = 164 if has_yesterday else 132
    row_h = 88
    removed_count = min(5, len(removed_rows))
    removed_h = 0 if not removed_rows else 76 + removed_count * 52
    footer_h = 78
    height = header_h + row_h * max(1, len(rows)) + removed_h + footer_h

    img = Image.new("RGB", (width, height), "#f7f8fa")
    draw = ImageDraw.Draw(img)
    accent = "#1455d9"

    draw.rounded_rectangle(
        (24, 24, width - 24, height - 24),
        radius=18,
        fill="white",
        outline="#d7dce2",
        width=2,
    )
    draw.text((margin, 38), "Recruiting roles for Singapore / Remote", fill="#111827", font=font_title)
    summary = (
        f"{total_roles} matching roles across {company_count} companies | "
        f"{datetime.now().strftime('%Y-%m-%d')}"
    )
    draw.text((margin, 84), summary, fill="#4b5563", font=font_sub)
    if has_yesterday:
        removed_count_text = len(removed_rows)
        if new_count or removed_count_text:
            change_text = f"Changed vs yesterday: +{new_count} new, -{removed_count_text} removed"
            change_fill = "#166534"
        else:
            change_text = "Same as yesterday"
            change_fill = "#4b5563"
        draw.text((margin, 114), change_text, fill=change_fill, font=font_sub)

    x_company = margin
    x_title = 230
    x_location = 790
    x_posted = 1210
    x_url = 1340
    y = header_h

    draw.rectangle((margin, y - 8, width - margin, y + 30), fill="#eef3ff")
    for x, label in [
        (x_company, "Company"),
        (x_title, "Role"),
        (x_location, "Location"),
        (x_posted, "Posted"),
        (x_url, "Link"),
    ]:
        draw.text((x, y), label, fill=accent, font=font_header)
    y += 42

    for idx, row in enumerate(rows):
        is_new = row.get("status") == "NEW"
        row_fill = "#ecfdf3" if is_new else "#fbfcfe"
        if idx % 2 == 1:
            draw.rectangle((margin, y - 12, width - margin, y + row_h - 16), fill=row_fill)
        elif is_new:
            draw.rectangle((margin, y - 12, width - margin, y + row_h - 16), fill=row_fill)

        draw.text((x_company, y), row["company"][:20], fill="#111827", font=font_cell)
        if is_new:
            draw.rounded_rectangle((x_company, y + 28, x_company + 48, y + 50), radius=5, fill="#16a34a")
            draw.text((x_company + 9, y + 31), "NEW", fill="white", font=font_small)

        for j, line in enumerate(textwrap.wrap(row["title"], width=52)[:2]):
            draw.text((x_title, y + j * line_h), line, fill="#111827", font=font_cell_bold if is_new else font_cell)

        for j, line in enumerate(textwrap.wrap(row["location"], width=42)[:2]):
            draw.text((x_location, y + j * line_h), line, fill="#374151", font=font_cell)

        draw.text((x_posted, y), row["posted"], fill="#374151", font=font_cell)
        draw.text((x_url, y), "Open job", fill=accent, font=font_cell)
        short_url = row["url"].replace("https://", "")
        short_url = short_url[:42] + ("..." if len(short_url) > 42 else "")
        draw.text((x_url, y + line_h), short_url, fill="#6b7280", font=font_small)
        y += row_h

    if not rows:
        draw.text((margin, y), "No matching roles found today.", fill="#111827", font=font_cell)
        y += row_h

    if removed_rows:
        y += 8
        draw.rectangle((margin, y, width - margin, y + 38), fill="#fff7ed")
        draw.text((margin + 12, y + 9), "Removed since yesterday", fill="#9a3412", font=font_header)
        y += 52
        for row in removed_rows[:5]:
            company = row["company"][:22]
            title = row["title"]
            location = row["location"]
            draw.text((margin, y), company, fill="#7c2d12", font=font_cell_bold)
            draw.text((x_title, y), textwrap.shorten(title, width=58, placeholder="..."), fill="#7c2d12", font=font_cell)
            draw.text((x_location, y), textwrap.shorten(location, width=48, placeholder="..."), fill="#9a3412", font=font_cell)
            y += 52

    footer_y = height - footer_h + 16
    note = (
        "Filters: recruit / talent acquisition; excludes sourcer, coordinator, "
        "HRBP, people partner; Singapore or Remote."
    )
    draw.text((margin, footer_y), note, fill="#6b7280", font=font_small)
    if errors:
        draw.text(
            (margin, footer_y + 24),
            f"Note: {errors} source pages were blocked or unavailable; other sources completed.",
            fill="#9a3412",
            font=font_small,
        )

    img.save(png_path)
    return png_path


def send_telegram_photo(token: str, chat_id: str, photo_path: Path, caption: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    data = {"chat_id": chat_id}
    if caption:
        data["caption"] = caption
    with photo_path.open("rb") as photo:
        response = requests.post(
            url,
            data=data,
            files={"photo": photo},
            timeout=45,
        )
    response.raise_for_status()


def comparable_jobs(df: pd.DataFrame) -> List[tuple[str, ...]]:
    cols = [column for column in COMPARE_COLUMNS if column in df.columns]
    if not cols:
        return []

    comparable = df[cols].fillna("").astype(str)
    jobs = []
    for record in comparable.to_dict("records"):
        jobs.append(tuple(record[column].strip().lower() for column in cols))
    return sorted(jobs)


def normalize_value(value: object) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip().lower()


def row_key(row: pd.Series) -> tuple[str, ...]:
    return tuple(normalize_value(row.get(column)) for column in COMPARE_COLUMNS)


def display_location(row: pd.Series) -> str:
    location = "" if pd.isna(row.get("location")) else str(row.get("location") or "")
    remote = "" if pd.isna(row.get("remote_status")) else str(row.get("remote_status") or "")
    if not remote or normalize_value(remote) == normalize_value(location):
        return location
    return f"{location} ({remote})"


def load_yesterday(yesterday_path: Path) -> Optional[pd.DataFrame]:
    if not yesterday_path.exists():
        return None
    return pd.read_csv(yesterday_path)


def removed_job_rows(previous_df: Optional[pd.DataFrame], current_keys: set[tuple[str, ...]]) -> List[Dict[str, str]]:
    if previous_df is None:
        return []

    rows: List[Dict[str, str]] = []
    for _, row in previous_df.iterrows():
        if row_key(row) in current_keys:
            continue
        rows.append(
            {
                "company": str(row.get("company") or ""),
                "title": str(row.get("title") or ""),
                "location": display_location(row),
            }
        )
    return rows


def main() -> None:
    load_env(ROOT / ".env.telegram")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")

    companies = load_companies()
    df, errors = run_scrape(
        companies,
        location_filter="Singapore, Remote",
        min_score=0,
        fetch_descriptions=True,
        max_jobs_per_company=100,
    )

    today = datetime.now()
    csv_path = ROOT / "reports" / f"recruiting_jobs_{today.strftime('%Y-%m-%d')}.csv"
    yesterday_path = ROOT / "reports" / f"recruiting_jobs_{(today - timedelta(days=1)).strftime('%Y-%m-%d')}.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    previous_df = load_yesterday(yesterday_path)
    previous_keys = set(comparable_jobs(previous_df)) if previous_df is not None else set()
    current_keys = set(comparable_jobs(df))
    same_as_yesterday = previous_df is not None and current_keys == previous_keys
    removed_rows = removed_job_rows(previous_df, current_keys)

    rows: List[Dict[str, str]] = []
    for _, row in df.head(16).iterrows():
        rows.append(
            {
                "company": str(row.get("company") or ""),
                "title": str(row.get("title") or ""),
                "location": display_location(row),
                "posted": str(row.get("posted_date") or "")[:10],
                "url": str(row.get("job_url") or ""),
                "status": "NEW" if previous_df is not None and row_key(row) not in previous_keys else "",
            }
        )

    df.to_csv(csv_path, index=False)

    photo_path = make_report_image(
        rows,
        total_roles=len(df),
        company_count=0 if df.empty else int(df["company"].nunique()),
        errors=len(errors),
        new_count=len(current_keys - previous_keys) if previous_df is not None else 0,
        removed_rows=removed_rows,
        has_yesterday=previous_df is not None,
    )
    photo_caption = "same as yesterday" if same_as_yesterday else ""
    send_telegram_photo(token, chat_id, photo_path, photo_caption)
    print(photo_path)


if __name__ == "__main__":
    main()
