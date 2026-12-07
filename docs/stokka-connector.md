# Stokka WMS connector

Use the connector for submitted sales orders fulfilled entirely by one Stokka site. The ERP user sends the order from TiTechERP, warehouse staff allocate, pick, and ship in Stokka, and the ERP user checks the shipment. TiTechERP prepares a linked draft Delivery Note after it verifies the shipped quantities. Review and submit it in TiTechERP to post stock.

## Configure staging

1. Deploy the companion Stokka API change and apply its PostgreSQL migrations. Set server-side environment variables `TITECHERP_TENANT_ID`, `TITECHERP_SITE_ID`, and `TITECHERP_TOKEN`. Use a random secret of at least 32 characters. The credential can only create and read connector orders for this tenant and site.
2. Deploy the TiTechERP change and migrate the site to add its Sales Order fields. Set `stokka_wms` in the server's site configuration. The following values illustrate the settings. Keep the token out of Git, logs, screenshots, and client-side code.

```json
{
  "stokka_wms": {
    "url": "https://stokka.example.com/api",
    "token": "SAME_SERVER_SIDE_TOKEN_AS_STOKKA",
    "company": "Your ERP Company",
    "warehouse": "Stokka Warehouse - CO",
    "order_namespace": "unique-and-stable-for-this-erp-site"
  }
}
```

For a deployment using Stokka's web proxy, include its `/api` prefix. For a directly reachable API with the Stokka edge requirement disabled, use the API origin instead. Keep the existing edge controls in place where they are already enabled. The ERP connects outward, so it can remain behind the SSH tunnel.

Match ERP Item Codes to Stokka SKUs and use the same stock unit on both sides. Ensure the Stokka site has test stock and that the ERP warehouse has appropriate opening stock before submitting the Delivery Note. For client-owned Stokka stock, the Stokka product owner must match the ERP customer display name.

## Test one order

1. Submit a sales order for the configured company and warehouse with one ordinary stock item and a whole stock quantity. Choose **Stokka WMS → Send to Stokka**. Check that the generated order number appears in Stokka. Retrying the same export after a timeout returns the same order if the payload is unchanged.
2. Allocate, pick, and ship the order in Stokka. Before shipment, **Check Stokka Shipment** shows the current status without creating any Delivery Note.
3. In TiTechERP, choose **Stokka WMS → Check Stokka Shipment**. Confirm that a draft Delivery Note opens with the correct items, quantities, warehouse, and Sales Order links. Check again and verify it returns the same draft.
4. Review the draft, then submit it if the test data is correct. Check both stock ledgers for the expected stock movement.

The initial connector handles one company and warehouse mapping, full shipments, and untracked stock items. Partial shipments, serials, batches, transfers, and automatic cancellation synchronization need separate workflows. If you need to cancel an exported order, cancel fulfillment in Stokka before canceling the ERP order. Keep the order namespace stable across deployments.
