frappe.ui.form.on("Stokka Connection", {
	refresh(frm) {
		frm.set_query("warehouse", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("item", "stock_items", () => ({
			filters: { disabled: 0, is_stock_item: 1, has_serial_no: 0, has_batch_no: 0 },
		}));
		if (frm.is_new()) {
			frm.add_custom_button(__("Connect to Stokka Automatically"), () => {
				const dialog = new frappe.ui.Dialog({
					title: __("Connect to Stokka"),
					fields: [
						{ fieldname: "api_url", label: __("Stokka API URL"), fieldtype: "Data", reqd: 1 },
						{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1 },
						{
							fieldname: "warehouse",
							label: __("ERP Warehouse"),
							fieldtype: "Link",
							options: "Warehouse",
							reqd: 1,
							get_query: () => ({ filters: { company: dialog.get_value("company"), is_group: 0 } }),
						},
					],
					primary_action_label: __("Continue to Stokka"),
					async primary_action(values) {
						const result = await frappe.xcall("erpnext.erpnext_integrations.stokka.start_pairing", {
							...values,
							erp_url: window.location.origin,
						});
						window.location.href = result.url;
					},
				});
				dialog.show();
			});
		}
		if (!frm.is_new() && frm.doc.enabled) {
			frm.add_custom_button(__("Sync Items and Stock"), async () => {
				await frappe.xcall("erpnext.erpnext_integrations.stokka.sync_catalog", {
					connection: frm.doc.name,
				});
				await frm.reload_doc();
				frappe.show_alert(__("Stokka stock levels updated"));
			});
			frm.add_custom_button(__("Compare Stock Now"), async () => {
				const result = await frappe.xcall("erpnext.erpnext_integrations.stokka.check_stock", {
					connection: frm.doc.name,
				});
				await frm.reload_doc();
				frappe.show_alert(
					result.differences.length
						? __("{0} item(s) differ. See Stock Differences.", [result.differences.length])
						: __("ERP and Stokka stock agree")
				);
			});
		}
	},
});
