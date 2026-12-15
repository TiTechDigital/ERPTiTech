frappe.ui.form.on("HR Directory Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Pass Employees To ERP Now"), async () => {
			const r = await frappe.xcall("erpnext.erpnext_integrations.hr_directory.sync_now");
			frappe.show_alert({ message: r, indicator: "green" });
			frm.reload_doc();
		});
	},
});
