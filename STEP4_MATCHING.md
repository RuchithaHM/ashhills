# ASHLOOP Step 4: Intelligent application matching

## Run the app

From Windows PowerShell:

```powershell
Set-Location 'C:\Users\ruchi\Downloads\ashloop'
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The app keeps the existing quality testing and passport pages. On startup it creates missing tables and adds missing Step 4 columns using SQLite `ALTER TABLE`; it does not drop, rebuild, or clear existing records.

## Sign in as an administrator

Only an Administrator can create or change application specifications. If no administrator account exists, configure the one-time bootstrap token described in [Step 5 setup](</C:/Users/ruchi/Downloads/ashloop/STEP5_MARKETPLACE.md>) and register an Administrator from Marketplace home.

## Configure application limits

Open **Application specifications** and select one of the six application types or enter a custom type. Enter the industry, buyer when applicable, specification revision, a traceable standard/contract reference, and any additional conditions. Add each required laboratory parameter with its unit, comparison rule, and scoring weight.

ASHLOOP does not prefill industrial limits. Every configured laboratory result must be explicitly marked Verified before it can satisfy a requirement. Unit conversions are not assumed; a mismatched unit is reported and requires an appropriately recorded result.

## Optional synthetic example

This creates one clearly labelled synthetic specification in the configured database. Its numbers are for local software demonstration only and are not industrial standards. It does not create or change batches, samples, or laboratory results.

```powershell
python seed_data.py
```

To use only temporary test data, run the test suite instead; it uses isolated in-memory databases and does not modify `data\ashloop.db`.

## Use the matching pages

1. Evaluate one batch against a selected specification, or use **Application recommendations** to evaluate it against every active specification.
2. Review **Matching results dashboard** for latest outcomes by batch/specification.
3. Open **Detailed matching report** to inspect the passport summary, matched requirements, verification states, weighted score, and download a CSV.
4. Buyers can sign in and use **Buyer-specific matching** to compare their own requirements against active supplier listings.

The weighted score is `(sum of weights for passed verified parameters / sum of weights for passed or failed verified parameters) × 100`. Coverage shows what portion of all required weight has a valid verified result. Missing, unverified, rejected, and unit-mismatched values are excluded from the score and reduce coverage. The score never overrides a failed or incomplete mandatory specification and is not regulatory certification.

## Verify

```powershell
python -m compileall -q app.py quality_evaluation.py marketplace.py database app_pages tests seed_data.py
python -m unittest discover -s tests -v
```
