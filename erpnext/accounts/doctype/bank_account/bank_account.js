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

		const can_use_bank_feed =
			Boolean(frappe.boot.enable_banking_mode) &&
			!frm.is_new() &&
			frm.doc.is_company_account &&
			!frm.doc.disabled &&
			frappe.user.has_role("System Manager");
		frm.toggle_display("enable_banking_sandbox_section", can_use_bank_feed);
		if (can_use_bank_feed) {
			const methods = "erpnext.erpnext_integrations.enable_banking.";
			const group = __("Bank Feed");
			frm.add_custom_button(__("Connect Bank"), () => erpnext.banking_feed.connect(frm), group);
			frm.add_custom_button(__("Sync Now"), async () => {
				const result = await frappe.xcall(methods + "sync_transactions", { bank_account: frm.doc.name });
				await frm.reload_doc();
				frappe.msgprint(__("Imported: {0}. Duplicates: {1}. Skipped: {2}.", [
					result.imported, result.duplicates, result.skipped,
				]) + (result.matched !== undefined
					? " " + __("Auto-matched: {0}. Posted by rules: {1}.", [result.matched, result.posted || 0])
					: "") + (result.invoices !== undefined ? " " + __("Invoices paid: {0}.", [result.invoices]) : ""));
			}, group);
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
				group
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

frappe.provide("erpnext.banking_feed");

erpnext.banking_feed.connect = function (frm) {
	const methods = "erpnext.erpnext_integrations.enable_banking.";
	const refresh = async () => {
		const values = dialog.get_values(true) || {};
		if (!values.country || values.country.length !== 2) return;
		const banks = await frappe.xcall(methods + "list_banks", {
			country: values.country,
			psu_type: values.psu_type,
		});
		dialog.set_df_property("bank", "options", banks.map((bank) => bank.name));
		dialog.refresh();
	};
	const dialog = new frappe.ui.Dialog({
		title: __("Connect Bank"),
		fields: [
			{ fieldname: "country", fieldtype: "Data", label: __("Country (2 letters)"), default: "IT", reqd: 1, change: refresh },
			{
				fieldname: "psu_type",
				fieldtype: "Select",
				label: __("Account type"),
				options: [
					{ label: __("Business"), value: "business" },
					{ label: __("Personal"), value: "personal" },
				],
				default: "business",
				reqd: 1,
				change: refresh,
			},
			{ fieldname: "bank", fieldtype: "Autocomplete", label: __("Bank"), reqd: 1, options: [] },
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${__(
					"You will be sent to your bank to approve read-only access. Renewal is needed before access expires."
				)}</p>`,
			},
		],
		primary_action_label: __("Continue to bank"),
		primary_action: async (values) => {
			dialog.hide();
			const url = await frappe.xcall(methods + "start_consent", {
				bank_account: frm.doc.name,
				bank: values.bank,
				country: values.country.toUpperCase(),
				psu_type: values.psu_type,
			});
			window.location.assign(url);
		},
	});
	dialog.show();
	refresh();
};
