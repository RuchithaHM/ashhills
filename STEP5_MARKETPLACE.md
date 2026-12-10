# ASHLOOP Step 5: Smart buyer marketplace

## Run the app

From Windows PowerShell:

```powershell
Set-Location 'C:\Users\ruchi\Downloads\ashloop'
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The marketplace home is now the landing page. Existing Step 1–4 pages remain in the navigation. On startup, SQLAlchemy creates only missing marketplace tables in the existing SQLite database; it does not drop tables or delete records.

## Create the first administrator

Self-registration is limited to buyers, suppliers, and transporters. To enable a one-time administrator account, set a private bootstrap token in the PowerShell process used to launch Streamlit. The token is never stored in the database; the account password is stored as a salted scrypt hash.

```powershell
$env:ASHLOOP_ADMIN_BOOTSTRAP_TOKEN = 'replace-with-a-long-random-secret'
python -m streamlit run app.py
```

On Marketplace home, register an Administrator account with that token, then remove the environment variable and restart the app:

```powershell
Remove-Item Env:ASHLOOP_ADMIN_BOOTSTRAP_TOKEN
```

Use a unique, private token and password. Do not commit either value to the project.

## Supplier setup

1. Register and sign in as a Supplier.
2. Register a plant whose name matches the existing `power_plant` value on its ash batch.
3. Open **Create ash listing** and select only a batch from that plant.
4. Set listing quantity, price, minimum order, availability, and delivery terms.

Listing quantities are capped by the batch inventory and existing active listings. Suppliers can only publish and withdraw their own plant listings. Laboratory verification is read from the existing quality passport records and is not inferred from user-entered listing text.

## Buyer setup

1. Register and sign in as a Buyer.
2. Submit an ash requirement with a delivery location, quantity, optional budget, and delivery date.
3. Add mandatory laboratory limits as JSON, for example:

```json
{"Fineness":{"unit":"%","min":70},"Loss on Ignition":{"unit":"%","max":5}}
```

An existing active application specification can also be linked. Matching uses the Step 4 evaluator and requires every mandatory quality parameter to have a verified result in the required unit and within its limit. Missing or unverified quality never produces a suitable recommendation.

## Marketplace workflow

Browse and filter listings, inspect their passports, send an enquiry, respond as the supplier, and accept or reject as the buyer. An accepted enquiry can be converted into a purchase order. Suppliers advance fulfilment through confirmation, processing, and dispatch. The buyer must explicitly mark delivery. An open order reserves listing quantity; cancelled orders release it. Potential matches remain informational and do not represent an order or regulatory approval.

## Verify

```powershell
python -m compileall -q app.py marketplace.py database app_pages tests
python -m unittest discover -s tests -v
```

Marketplace workflow tests use simulated records in an isolated in-memory database and do not modify `data\ashloop.db`.
