frappe.ui.form.on("E-Invoice Settings", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Test Connection"), () => {
			frm.call("test_connection").then((r) => {
				const rows = (r.message || []).map(
					(c) => `${frappe.utils.escape_html(c.fiscal_id)} - ${frappe.utils.escape_html(c.name)}`
				);
				frappe.msgprint({
					title: __("Connection OK"),
					indicator: "green",
					message: rows.length
						? rows.join("<br>")
						: __("The token works, but no company is registered with the provider yet."),
				});
			});
		});
		frm.dashboard.add_comment(
			frm.doc.environment === "Production"
				? __("Production: invoices are sent for real to the Agenzia delle Entrate.")
				: __("Sandbox: nothing is sent to the Agenzia delle Entrate."),
			frm.doc.environment === "Production" ? "red" : "blue",
			true
		);
	},
});
