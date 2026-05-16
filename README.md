# Recruiting Role Finder

Streamlit app for finding recruiting roles at Fortune 500 AI companies and AI-heavy tech companies while excluding sourcer and HR business partner roles.

## Run

```bash
python3 -m pip install -r requirements.txt
python3 -m streamlit run app.py
```

## What It Finds

The default title search term is `recruit`, which catches roles such as:

- Recruiter
- Technical Recruiter
- GTM Recruiter
- Executive Recruiter
- Recruiting Manager
- Talent Acquisition Partner
- Talent Advisor

The default filters exclude:

- Sourcer
- Talent Sourcer
- HR Business Partner
- HRBP
- People Business Partner
- People Partner
- Coordinator
- Employee Relations
- Compensation, Benefits, and Payroll roles

## Company Sources

The seed list lives in `data/target_companies.csv`. The app supports:

- Ashby
- Greenhouse
- Lever
- SmartRecruiters
- Workday
- Generic HTML fallback

The app searches the built-in target list by default. Use official company career pages and ATS boards. Avoid scraping LinkedIn directly unless you have an approved export or API path.

## CSV Schema

```csv
name,company_type,ats,board_token,careers_url,workday_tenant,workday_site,notes
OpenAI,AI,ashby,openai,https://jobs.ashbyhq.com/openai,,,Strategic AI lab and product company
NVIDIA,Fortune500_AI,workday,,https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite,nvidia,NVIDIAExternalCareerSite,Fortune 500 AI infrastructure leader
```

For Greenhouse and Lever, `board_token` is the company board slug. For Workday, use `workday_tenant` and `workday_site`.
