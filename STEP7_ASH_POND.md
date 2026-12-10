# Step 7: Ash Pond Recovery and Environmental Monitoring

Step 7 adds additive SQLAlchemy tables for ash ponds, daily pond inventory, recovery assessments, environmental inspections and measurements, approved site-specific measurement limits, and follow-up alerts. It reuses marketplace users/plants and can link recovery economics to a saved Step 6 delivered-cost estimate. Existing Steps 1–6 tables and records are retained; the app's existing startup `create_all` creates only missing tables.

## Run on Windows PowerShell

From the project directory:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Sign in through Marketplace home. Register a supplier or administrator account for pond operations; administrator access is required to configure thresholds, verify measurements, explicitly approve recovery, and record an over-capacity exception review.

## Verify

```powershell
python -m unittest discover -s tests -v
```

Step 7 tests use a separate in-memory database and labelled simulated records. They do not seed or change `data\ashloop.db`.

## Inventory and review rules

- Current inventory is previous inventory + inflow − outflow − recovered quantity. Record outflow separately and exclude recovered ash from that field so recovery is subtracted once.
- Only one daily record per pond per date is accepted. New entries must follow the latest record; saved history is preserved rather than silently rewritten.
- Negative inventory is rejected. Above-capacity inventory requires an administrator's explicit exception and review reason and creates an alert. Remaining capacity can be negative in that reviewed exception record.
- Capacity and inspection alerts are based on entered inventory and site-configured schedules. They are not structural safety evaluations or breach predictions.
- Environmental measurement alerts require an administrator-configured limit tied to a site procedure and exact unit. No universal or regulatory limits are seeded. Measurements remain pending unless an administrator records laboratory verification.
- Recovery cost equals excavation + processing + testing + transport + other cost. Revenue uses expected usable output, not all excavated tonnes. A positive economic difference never auto-approves recovery.
- Approval is a separate administrator action requiring completed sampling, verified laboratory results, an identified potential buyer, an approved environmental assessment, applicable approvals, and non-negative estimated economics.
- Visual inspection notes do not prove contamination or structural safety. No live sensor integration or breach prediction is claimed.

## Pages

Ash Pond Registration; Pond Inventory Management; Capacity Monitoring Dashboard; Legacy Ash Recovery Assessment; Environmental Inspection Records; Environmental Measurements; Alerts and Follow-up Actions; Historical Analytics.
