// Send an Italian Sales Invoice to the SdI through the e-invoice provider, and show how the delivery is going.
frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || !frm.doc.company_tax_id) return;
		const status = frm.doc.einvoice_status || "";
		const inFlight = ["Queued", "Sent", "Delivered", "Accepted", "Unknown"].includes(status);
		const call = (method, args, done) =>
			frappe.call({ method: `erpnext.erpnext_integrations.einvoice.frappe_glue.${method}`, args, freeze: true }).then(
				(r) => {
					done && done(r.message);
					frm.reload_doc();
				}
			);
		if (!inFlight) {
			frm.add_custom_button(
				status ? __("Send to SdI Again") : __("Send to SdI"),
				() => call("send_sales_invoice", { docname: frm.doc.name, resend: status ? 1 : 0 }, () =>
					frappe.show_alert({ message: __("Sent to the provider"), indicator: "green" })),
				__("E-Invoice")
			);
		}
		if (frm.doc.einvoice_provider_id) {
			frm.add_custom_button(
				__("Refresh Delivery Status"),
				() => call("refresh_sales_invoice", { docname: frm.doc.name }, (s) =>
					frappe.show_alert({ message: __("Status: {0}", [__(s)]), indicator: "blue" })),
				__("E-Invoice")
			);
		}
		if (status) {
			const colour = { Delivered: "green", Accepted: "green", Rejected: "red", Refused: "red", Error: "red", "Not Delivered": "orange" }[status] || "blue";
			frm.dashboard.add_indicator(__("SdI: {0}", [__(status)]), colour);
		}
		if (status === "Rejected" && frm.doc.einvoice_resend_by) {
			frm.dashboard.add_comment(
				__("Discarded by the SdI: correct it and send it again by {0} (indicative deadline, confirm it with your accountant).", [
					frappe.datetime.str_to_user(frm.doc.einvoice_resend_by),
				]),
				"red",
				true
			);
		}
	},
});
