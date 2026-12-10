# Step 6: Smart Transport and Cost Optimization

Step 6 adds transporter profiles, manually entered transport quotations, a validated delivered-cost calculator, quotation comparison, processing economics, dashboards, and downloadable reports. It reuses the Step 5 users, buyer requirements, supplier listings, and Step 3/4 batch and quality-evaluation records. New tables are additive and created by the existing `initialize_database()` call; existing records are preserved.

Distances and rates are always entered by a user. A transport quotation has exactly one rate type: cost per trip or cost per kilometre. Handling and other per-trip charges are multiplied by the calculated number of trips. Testing and other fixed charges are totals. The system does not book a transporter or assert that processed ash is suitable. Processing estimates remain marked **Retesting required** until fresh sampling, verified results, and a new Step 4 evaluation are completed.

## Run on Windows PowerShell

From the project directory:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Sign in or register through Marketplace home. Use buyer, supplier, or transporter accounts for the relevant Step 6 pages. Transporter accounts manage their profile and submit quotes; suppliers may submit transport quotes for their own listings; buyers can estimate landed costs for their own requirements.

## Verify calculations

```powershell
python -m unittest discover -s tests -v
```

The Step 6 test fixtures are synthetic and visibly labelled. They do not add demo records to the live database.

## Calculation notes

- Trips use `ceiling(required quantity / vehicle capacity)`.
- Material cost is quantity times active listing price.
- Transport cost is trips times quoted trip cost, or trips times distance times quoted per-kilometre rate.
- Supplier gross revenue is material revenue. Net return subtracts only supplier costs explicitly entered by the estimator; the system does not presume who pays transport or testing.
- Potential savings appear only when an alternative delivered-cost baseline is entered, and are calculated as baseline minus this estimate.
- Processing net return subtracts processing and additional testing charges from projected processed-material revenue. It is a financial estimate, not a quality prediction.

## Pages

Transporter management; Add transport quotation; Cost calculator; Transport comparison; Processing cost analysis; Economic viability dashboard; Detailed cost report.
