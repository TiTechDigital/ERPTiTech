# Stokka WMS connector

TiTechERP owns the item codes, names, and stock units selected for syncing. Stokka reports warehouse quantities and fulfills sales orders. TiTechERP shows Stokka's balances as reference data. Only submitting a regular Delivery Note posts the shipment to the ERP stock ledger.

## Deploy and pair

1. Deploy the companion Stokka API and frontend changes and apply PostgreSQL migrations **038 and 039**. Deploy the TiTechERP change and migrate each ERP site. Enable its scheduler and run a long queue worker.
2. In Stokka, sign in as an admin. Go to **Settings → Integrations → Connect TiTechERP**, select the warehouse, and enter a stable name for the ERP site. Enter this callback using that ERP site's reachable HTTPS origin to receive shipment events:
   `https://erp.example.com/api/method/erpnext.erpnext_integrations.stokka.shipment_webhook`
3. Copy the Connection ID, API token, and webhook signing secret into **Stokka Connection → New** in TiTechERP. The API token and signing secret are displayed once in Stokka. The bearer token is stored as a hash in Stokka. TiTechERP stores both secrets using Frappe Password fields.
4. For **Stokka API URL**, enter the HTTPS address of the Stokka API. When requests go through the Stokka web proxy, include `/api`, such as `https://stokka.example.com/api`. Select the ERP company and warehouse for this connection. Enable it and save.
5. For a private ERP deployment with no reachable HTTPS callback, leave the callback blank at pairing. Scheduled recovery still checks Stokka outbound and creates draft notes from confirmed shipments.

Pairing again with the same ERP site name and Stokka warehouse rotates its token and signing secret without changing the connection ID. Paste the new secrets into the existing TiTechERP record. Disconnecting in Stokka revokes the token and switches off its webhook. A separate pairing is needed for each mapped warehouse. No deployment environment variables are required when adding customers.

## Test items and stock

1. In **Stokka Connection**, add one or more test ERP Items to **Synced Items and Stokka Stock**. Use active, ordinary stock items. Item Codes become Stokka SKUs, and the stock unit must match any existing Stokka SKU.
2. Click **Sync Items and Stock**. Verify that Stokka has the selected SKUs and that TiTechERP shows on-hand, reserved, and available stock for the paired warehouse. The scheduler repeats this sync every 15 minutes. Unlisted items and other warehouses are outside the sync.
3. Receive some sample stock in Stokka and sync again. Verify that the reference balances update without a TiTechERP stock posting.

## Test one order

1. Submit a test Sales Order with a whole stock quantity for a selected SKU in the mapped warehouse. Choose **Stokka WMS → Send to Stokka**. Check that the generated order number appears in Stokka. An unchanged retry returns the same order if the first response was lost.
2. Allocate, pick, and ship the order in Stokka. The webhook queues a TiTechERP shipment check. The worker independently fetches the order and verifies shipped quantities before drafting a Delivery Note.
3. Refresh the Sales Order. Verify that **Stokka Delivery Note** points to one draft with the correct items, quantities, warehouse, and sales order links. Repeating the event or clicking **Check Stokka Shipment** returns the existing note.
4. To test recovery, use a test pairing without a callback. Verify that a confirmed shipment is picked up on a scheduled run. The job checks up to 50 outstanding orders per connection per interval and records a status on each Sales Order.
5. Review the draft, then submit it if the test data is correct. The ERP warehouse needs its own appropriate opening stock.

This version covers full shipments from one warehouse per order and untracked stock items. For cancellations before shipment, cancel fulfillment in Stokka before canceling the ERP order. Partial shipments, tracked stock, returns, and automatic cancellation synchronization need their own workflows.

Prototype orders exported by the old environment-variable connector lack a pairing ID. Review and close out those orders manually before using the paired connector for new orders.
