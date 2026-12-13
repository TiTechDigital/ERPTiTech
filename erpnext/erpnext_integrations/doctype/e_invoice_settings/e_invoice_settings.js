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
		const incoming = "erpnext.erpnext_integrations.einvoice.frappe_incoming";
		const companyPrompt = (title, callMethod, extra) =>
			frappe.prompt(
				[{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1 }].concat(extra || []),
				(v) =>
					frappe
						.call({ method: `${incoming}.${callMethod}`, args: v, freeze: true })
						.then((r) => frappe.msgprint({ title, indicator: "green", message: frappe.utils.escape_html(JSON.stringify(r.message || {})) })),
				title
			);
		frm.add_custom_button(
			__("Register Company at Provider"),
			() => companyPrompt(__("Register Company at Provider"), "register_company", [
				{ fieldname: "receive_supplier_invoices", fieldtype: "Check", label: __("Also receive supplier invoices") },
			]),
			__("Provider")
		);
		frm.add_custom_button(
			__("Turn Supplier Invoices On or Off"),
			() => companyPrompt(__("Supplier Invoices"), "set_supplier_invoice", [
				{ fieldname: "enabled", fieldtype: "Check", label: __("Receive supplier invoices"), default: 1 },
			]),
			__("Provider")
		);
		frm.add_custom_button(
			__("Export Safety Copies (ZIP)"),
			() => companyPrompt(__("Export Safety Copies (ZIP)"), "export_archive", [
				{ fieldname: "from_date", fieldtype: "Date", label: __("From"), reqd: 1, default: frappe.datetime.add_months(frappe.datetime.get_today(), -12) },
				{ fieldname: "to_date", fieldtype: "Date", label: __("To"), reqd: 1, default: frappe.datetime.get_today() },
			]),
			__("Provider")
		);
		frm.dashboard.add_comment(
			frm.doc.environment === "Production"
				? __("Production: invoices are sent for real to the Agenzia delle Entrate.")
				: __("Sandbox: nothing is sent to the Agenzia delle Entrate."),
			frm.doc.environment === "Production" ? "red" : "blue",
			true
		);
	},
});
