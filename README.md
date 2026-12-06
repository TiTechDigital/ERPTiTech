# TiTechERP

<img src="./erpnext/public/images/titecherp.svg" alt="TiTechERP logo" width="72" height="72">

TiTechERP brings accounting, sales, purchasing, inventory, manufacturing, assets, and project management together in one ERP application.

## Development setup

This branch requires Python 3.14 or newer and Frappe 17. Set up a compatible Bench environment using the [Frappe installation guide](https://docs.frappe.io/framework/user/en/installation).

From your Bench directory, create a local site and install TiTechERP.

```sh
bench new-site titecherp.localhost
bench get-app --branch develop erpnext https://github.com/TiTechDigital/ERPTiTech.git
bench --site titecherp.localhost install-app erpnext
bench start
```

Open [TiTechERP locally](http://titecherp.localhost:8000). Bench commands use the internal app ID `erpnext`.

If you are updating an existing site, run `bench --site titecherp.localhost migrate` and rebuild assets. A custom app name, logo, or favicon configured on the site may override the defaults.

## Project policies

- [Contributing](.github/CONTRIBUTING.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Security](SECURITY.md)

## License and attribution

TiTechERP is based on [ERPNext](https://github.com/frappe/erpnext) by Frappe Technologies and its contributors. The source is distributed under the [GNU General Public License v3](license.txt). See the [third-party attributions](attributions.md) and [upstream trademark policy](TRADEMARK_POLICY.md).
