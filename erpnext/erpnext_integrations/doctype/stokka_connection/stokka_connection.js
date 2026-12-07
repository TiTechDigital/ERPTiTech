frappe.ui.form.on("Stokka Connection", {
	refresh(frm) {
		frm.set_query("warehouse", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("item", "stock_items", () => ({
			filters: { disabled: 0, is_stock_item: 1, has_serial_no: 0, has_batch_no: 0 },
		}));
		if (!frm.is_new() && frm.doc.enabled) {
			frm.add_custom_button(__("Sync Items and Stock"), async () => {
				await frappe.xcall("erpnext.erpnext_integrations.stokka.sync_catalog", {
					connection: frm.doc.name,
				});
				await frm.reload_doc();
				frappe.show_alert(__("Stokka stock levels updated"));
			});
		}
	},
});
