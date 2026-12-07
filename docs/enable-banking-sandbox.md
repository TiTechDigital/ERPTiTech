# Enable Banking sandbox

This connector uses Mock ASPSP for read-only transaction imports. It supports manually triggered syncs on a company Bank Account. Use a test company and ledger account in the same currency as the mock account.

## Configure the site

Register a sandbox application with Account Information enabled. Its redirect URL must match the site origin and end in `/banking/enable-banking/callback`. For the local test site, use `http://titecherp-dev.localhost:8001/banking/enable-banking/callback`.

Keep the downloaded PEM outside the repository. Restrict its file permissions and make it readable by the user running Bench. From the Bench directory, set the site configuration using your application ID and the absolute path to the PEM.

```bash
bench --site titecherp-dev.localhost set-config --parse enable_banking_sandbox '{
  "app_id": "YOUR_SANDBOX_APPLICATION_ID",
  "private_key_path": "/absolute/path/to/your-sandbox-key.pem",
  "redirect_url": "http://titecherp-dev.localhost:8001/banking/enable-banking/callback"
}'
bench --site titecherp-dev.localhost migrate
bench build --app erpnext
bench start
```

## Test an import

1. Sign in as a System Manager. Open a saved, active company Bank Account that links to a bank ledger account.
2. Select **Banking Sandbox → Connect Mock Bank**. Approve access to exactly one mock account with booked transactions. The provider returns you to the Bank Account form.
3. Select **Banking Sandbox → Sync Mock Transactions**. Check the imported count and open Bank Reconciliation for the same account.
4. Sync again. The same transactions should be reported as duplicates, with zero new transactions.
5. Reconnect from the Bank Account when consent expires.

The connector imports booked credits and debits with a stable provider reference and a matching currency. It reports skipped and duplicate rows separately. It does not reconcile entries automatically.
