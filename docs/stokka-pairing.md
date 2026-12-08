# Stokka one-click pairing (contract)

TiTechERP side is implemented (`erpnext/erpnext_integrations/stokka.py`: `start_pairing`, `finish_pairing`,
and the **Connect to Stokka Automatically** button on a new Stokka Connection).
**The Stokka side is not built yet.** Until it exists the button leads to a missing page; use the manual
copy-paste setup instead.

## Flow

1. In TiTechERP the admin clicks **Connect to Stokka Automatically**, enters the Stokka API URL, company
   and warehouse. The ERP stores a single-use `state` (10 minutes, bound to that admin) and sends the
   browser to:

   `GET {stokka-web-origin}/connect/titecherp?state=<state>&return=<erp return url>&callback=<erp webhook url>`

   `stokka-web-origin` is the origin of the API URL entered (for `https://wms.titechdigital.it/api` it is
   `https://wms.titechdigital.it`).

2. **Stokka must:** require a signed-in Stokka admin, show "Allow `<erp host>` to connect as TiTechERP for
   site X?", and on Allow create the `titecherp_connections` row (token, webhook secret, callback URL = the
   `callback` parameter, endpoint). It must only accept `https` `return` and `callback` URLs on the same
   host. It then redirects the browser to
   `<return>?code=<one-time code>&state=<state>`.
   The code is single use, expires in at most 5 minutes, and must not contain the token or secret.

3. The ERP server redeems the code directly (the browser never sees the secrets):

   `POST {api_url}/integrations/titecherp/pair/redeem`
   body `{"code": "...", "callback_origin": "https://<erp host>"}`

   Stokka must check the code is unused, unexpired, and that `callback_origin` equals the origin of the
   callback stored in step 2. Response `200`:

   `{"connectionId": "<uuid>", "token": "...", "webhookSecret": "..."}`

   Any other status refuses the pairing. The code is burned on first use, whatever the outcome.

4. The ERP creates or updates the Stokka Connection (encrypted token and secret, enabled), then opens it.

## Notes

- `state` is single use and checked against the logged-in ERP user, so a forged link cannot create a
  connection.
- Re-pairing an existing connection rotates the token and secret.
- No secret is placed in a URL.
