# Enable Banking: real banks (production)

Read-only. The connector imports booked transactions; it never moves money. Sandbox mode still works with the `enable_banking_sandbox` config key; production uses its own key, stored connections and transaction IDs, so the two never mix.

## What is automatic, and what is not
Automatic: syncing every 15 minutes after a bank is connected, duplicate protection, a 7-day overlap on each sync so late-booked items are not missed, daily expiry reminders (a Notification Log entry for every System Manager), and a "Reconnect required" status once access lapses.

Not automatic (it needs a person), by European banking rules: the first connection and every renewal need the account owner to log in at their own bank and approve. Bank consents last up to 90 to 180 days depending on the bank. The connector asks for the longest the bank allows.

Optional automatic reconciliation: tick **Auto-reconcile exact matches** on a Bank Account. After each sync, a transaction is reconciled on its own only when exactly one Payment Entry or Journal Entry has the same bank reference, currency and amount. It never creates vouchers or postings. Anything with no reference, no match, or more than one match stays in Bank Reconciliation for a person. It is off by default.

## One-time setup (you)
1. In the Enable Banking control panel, register a **production** application with Account Information enabled and download its private key. Ask Enable Banking whether a restricted mode exists for linking only your own accounts, and what approval customer accounts need.
2. Register this exact redirect URL: `https://<your-hostname>/banking/enable-banking/callback`.
3. Put the key on the server outside Git, owner-readable only, for example `/opt/titecherp-secrets/enable-banking-production.pem`.
4. Mount it read-only into **both** `backend` and `queue-long` (same as the sandbox key), at `/run/secrets/enable-banking-production.pem`.
5. Set the site config (replace the placeholders; the application ID is not a secret, the key file is):

```bash
bench --site <site> set-config --parse enable_banking '{
  "app_id": "YOUR_PRODUCTION_APPLICATION_ID",
  "private_key_path": "/run/secrets/enable-banking-production.pem",
  "redirect_url": "https://<your-hostname>/banking/enable-banking/callback"
}'
bench --site <site> migrate
```

Production requires an `https` redirect URL. When `enable_banking` is set it takes priority over the sandbox key on that site.

## Connect an account
1. Create or open a company Bank Account linked to a ledger account in the same currency. Enter its **IBAN**; if the bank returns several accounts, the IBAN decides which one is linked.
2. **Bank Feed → Connect Bank**, choose country, Business or Personal, and the bank, then approve at the bank.
3. Optionally set **Import Transactions From**; otherwise the first sync covers the last 90 days.
4. Scheduled sync switches on by itself. Check **Last Sync Result** on the Bank Account.

## Before customers connect real accounts
Bank transactions are sensitive personal and financial data. Have a domain, tested backups, restricted logins and a privacy review in place first.
