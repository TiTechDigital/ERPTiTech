frappe.ui.form.on("Semaforo Settings", {
	refresh(frm) {
		if (!frm.doc.enabled || !frappe.user.has_role("System Manager")) return;
		const run = (method, args) => async () => {
			const message = await frappe.xcall("erpnext.erpnext_integrations.semaforo." + method, args);
			frappe.show_alert({ message, indicator: "green" }, 7);
			frm.reload_doc();
		};
		frm.add_custom_button(__("Test The Connection"), run("test_connection"));
		frm.add_custom_button(__("Send Everything Now"), run("sync_now"));
	},
});
