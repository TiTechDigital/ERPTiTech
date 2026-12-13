frappe.ui.form.on("Received E-Invoice", {
	refresh(frm) {
		if (frm.is_new()) return;
		const m = "erpnext.erpnext_integrations.einvoice.frappe_incoming";
		if (frm.doc.status === "New" && !frm.doc.purchase_invoice) {
			frm.add_custom_button(__("Create Draft Purchase Invoice"), () =>
				frappe.call({ method: `${m}.create_purchase_invoice`, args: { received: frm.doc.name }, freeze: true }).then((r) => {
					frm.reload_doc();
					if (r.message) frappe.set_route("Form", "Purchase Invoice", r.message);
				})
			);
			frm.add_custom_button(__("Ignore"), () =>
				frappe.call({ method: `${m}.ignore_received`, args: { received: frm.doc.name } }).then(() => frm.reload_doc())
			);
		}
		frm.dashboard.add_comment(
			__("The draft is a starting point: check supplier, amounts and VAT before submitting it."),
			"blue",
			true
		);
	},
});
