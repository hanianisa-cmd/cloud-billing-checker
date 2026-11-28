# Cloud Billing Checker

I built this project to answer a billing analyst’s question: given a customer’s contract rate and recorded usage, is the invoice ready to send?

I tracked the work in a Jira Scrum sprint under story CBC-1, built the checker with Claude, and tested it against four sample invoices I prepared in Excel.
## Project screenshots

<img width="711" height="625" alt="image" src="https://github.com/user-attachments/assets/ba2cc3e7-2293-4334-b578-b92aa5a0efb9" />

<img width="854" height="415" alt="image" src="https://github.com/user-attachments/assets/c2998c3c-0aee-4f63-9ce1-ee5ddfe688c8" />


## Billing rule

The sample contract charges €1,000 per month plus €0.50 per extra unit. For 600 extra units, the expected invoice is €1,300. If usage is missing, the checker flags the invoice for review. Zero extra units is valid and leaves only the base fee.

## Test results

| Invoice | Expected | Invoiced | Result |
|---|---:|---:|---|
| INV-001 | €1,300 | €1,800 | €500 overcharge |
| INV-002 | €1,300 | €1,300 | OK |
| INV-003 | — | €1,000 | Missing usage |
| INV-004 | €1,000 | €1,000 | OK |

## What I caught during testing

On the first run, the checker interpreted `0.50` as `50` in my semicolon-separated Excel export. That pushed the expected amount for INV-001 to €31,000. I checked the calculation against the contract, corrected the decimal handling with Claude, and reran the same file.

The checker then flagged the €500 overcharge correctly. I opened the exported CSV and verified that it contained exactly the two invoices requiring review, INV-001 and INV-003. I recorded the results in Jira and marked CBC-1 as Done.

## Try it locally

With Python installed, run these commands from the project folder:

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install streamlit pandas
    python -m streamlit run app.py

Upload `sample_invoices.csv` and switch on **Needs review only** to see the two flagged invoices.
