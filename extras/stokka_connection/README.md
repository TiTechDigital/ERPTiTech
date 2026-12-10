# Stokka Connection (app)

Gives Stokka Connection its own tile on the apps screen, next to TiTechERP and Framework. The connection
itself (settings, pairing, stock comparison) stays in TiTechERP: nothing is moved or removed.

Why a separate app: in this Frappe version every installed app gets exactly one tile; extra entries in an
app's `add_to_apps_screen` are ignored.

## Install (on the bench that runs TiTechERP)
```bash
bench get-app /path/to/ERPTiTech/extras/stokka_connection   # or: pip install -e that folder
bench --site <site> install-app stokka_connection
bench --site <site> clear-cache
```
Uninstall: `bench --site <site> uninstall-app stokka_connection` (TiTechERP is untouched).
