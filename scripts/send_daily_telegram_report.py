from __future__ import annotations

import os
import sys
import textwrap
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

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


def make_report_image(rows: List[Dict[str, str]], total_roles: int, company_count: int, errors: int) -> Path:
    out_dir = ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    png_path = out_dir / f"recruiting_jobs_{stamp}.png"

    font_title = font("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
    font_sub = font("/System/Library/Fonts/Supplemental/Arial.ttf", 20)
    font_header = font("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 18)
    font_cell = font("/System/Library/Fonts/Supplemental/Arial.ttf", 17)
    font_small = font("/System/Library/Fonts/Supplemental/Arial.ttf", 14)

    width = 1700
    margin = 42
    line_h = 23
    header_h = 132
    row_h = 88
    footer_h = 78
    height = header_h + row_h * max(1, len(rows)) + footer_h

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
        if idx % 2 == 1:
            draw.rectangle((margin, y - 12, width - margin, y + row_h - 16), fill="#fbfcfe")

        draw.text((x_company, y), row["company"][:20], fill="#111827", font=font_cell)

        for j, line in enumerate(textwrap.wrap(row["title"], width=52)[:2]):
            draw.text((x_title, y + j * line_h), line, fill="#111827", font=font_cell)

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


def is_same_as_yesterday(df: pd.DataFrame, yesterday_path: Path) -> bool:
    if not yesterday_path.exists():
        return False
    previous_df = pd.read_csv(yesterday_path)
    return comparable_jobs(df) == comparable_jobs(previous_df)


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

    rows: List[Dict[str, str]] = []
    for _, row in df.head(16).iterrows():
        remote = row.get("remote_status") or ""
        location = row.get("location") or ""
        rows.append(
            {
                "company": str(row.get("company") or ""),
                "title": str(row.get("title") or ""),
                "location": location if not remote else f"{location} ({remote})",
                "posted": str(row.get("posted_date") or "")[:10],
                "url": str(row.get("job_url") or ""),
            }
        )

    today = datetime.now()
    csv_path = ROOT / "reports" / f"recruiting_jobs_{today.strftime('%Y-%m-%d')}.csv"
    yesterday_path = ROOT / "reports" / f"recruiting_jobs_{(today - timedelta(days=1)).strftime('%Y-%m-%d')}.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    same_as_yesterday = is_same_as_yesterday(df, yesterday_path)
    df.to_csv(csv_path, index=False)

    photo_path = make_report_image(
        rows,
        total_roles=len(df),
        company_count=0 if df.empty else int(df["company"].nunique()),
        errors=len(errors),
    )
    photo_caption = "same as yesterday" if same_as_yesterday else ""
    send_telegram_photo(token, chat_id, photo_path, photo_caption)
    print(photo_path)


if __name__ == "__main__":
    main()
