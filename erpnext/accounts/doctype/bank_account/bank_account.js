// Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Bank Account", {
	setup: function (frm) {
		frm.set_query("account", function () {
			return {
				filters: {
					account_type: "Bank",
					company: frm.doc.company,
					is_group: 0,
				},
			};
		});
		frm.set_query("party_type", function () {
			return {
				query: "erpnext.setup.doctype.party_type.party_type.get_party_type",
			};
		});
	},
	refresh: function (frm) {
		frappe.dynamic_link = { doc: frm.doc, fieldname: "name", doctype: "Bank Account" };

		frm.toggle_display(["address_html", "contact_html"], !frm.doc.__islocal);

		if (frm.doc.__islocal) {
			frappe.contacts.clear_address_and_contact(frm);
		} else {
			frappe.contacts.render_address_and_contact(frm);
		}

		const can_use_banking_sandbox =
			frappe.boot.enable_banking_sandbox &&
			!frm.is_new() &&
			frm.doc.is_company_account &&
			!frm.doc.disabled &&
			frappe.user.has_role("System Manager");
		frm.toggle_display("enable_banking_sandbox_section", Boolean(can_use_banking_sandbox));
		if (can_use_banking_sandbox) {
			const methods = "erpnext.erpnext_integrations.enable_banking.";
			frm.add_custom_button(__("Connect Mock Bank"), async () => {
				const url = await frappe.xcall(methods + "start_consent", { bank_account: frm.doc.name });
				window.location.assign(url);
			}, __("Banking Sandbox"));
			frm.add_custom_button(__("Sync Mock Transactions"), async () => {
				const result = await frappe.xcall(methods + "sync_transactions", { bank_account: frm.doc.name });
				await frm.reload_doc();
				frappe.msgprint(__("Imported: {0}. Duplicates: {1}. Skipped: {2}.", [
					result.imported, result.duplicates, result.skipped,
				]));
			}, __("Banking Sandbox"));
			const auto_sync = Boolean(frm.doc.enable_banking_auto_sync);
			frm.add_custom_button(
				auto_sync ? __("Disable Scheduled Sync") : __("Enable Scheduled Sync"),
				async () => {
					await frappe.xcall(methods + "set_scheduled_sync", {
						bank_account: frm.doc.name,
						enabled: !auto_sync,
					});
					await frm.reload_doc();
				},
				__("Banking Sandbox")
			);
		}

		if (frm.doc.integration_id) {
			frm.add_custom_button(__("Unlink external integrations"), function () {
				frappe.confirm(
					__(
						"This action will unlink this account from any external service integrating TiTechERP with your bank accounts. It cannot be undone. Are you certain ?"
					),
					function () {
						frm.set_value("integration_id", "");
					}
				);
			});
		}
	},
});
