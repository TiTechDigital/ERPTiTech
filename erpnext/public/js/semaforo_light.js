// Copyright (c) 2026, TiTech Digital and Contributors
// License: GNU General Public License v3. See license.txt

// The light above a Quotation or Sales Order: does this order earn money? The answer comes from Semaforo.
// This file is loaded once for each of the two forms, so everything is defined only the first time.
frappe.provide("erpnext.semaforo");

if (!erpnext.semaforo.ready) {
	Object.assign(erpnext.semaforo, {
		ready: true,

		watches(frm) {
			return frappe.boot.semaforo && frm.doc.company === frappe.boot.semaforo.company && frm.doc.docstatus !== 2;
		},

		/** Only what changes the answer, so that typing a note does not ask again. */
		question(frm) {
			const d = frm.doc;
			const rows = (list, keys) => (list || []).map((r) => Object.fromEntries(keys.map((k) => [k, r[k]])));
			return {
				doctype: d.doctype, company: d.company, customer: d.customer, quotation_to: d.quotation_to, party_name: d.party_name,
				items: rows(d.items, ["item_code", "qty", "stock_qty", "conversion_factor", "warehouse", "product_bundle", "base_net_amount", "base_amount", "amount"]).filter((r) => r.item_code && r.qty),
				taxes: rows(d.taxes, ["charge_type", "description", "account_head", "base_tax_amount"]).filter((r) => r.charge_type === "Actual"),
			};
		},

		later(frm) {
			clearTimeout(frm.semaforo_timer);
			frm.semaforo_timer = setTimeout(() => this.ask(frm), 700);
		},

		async ask(frm, again = true) {
			if (!this.watches(frm)) return this.show(frm, null);
			const question = this.question(frm), key = JSON.stringify([frm.doc.name, question]);
			if (!question.items.length) { frm.semaforo_key = null; return this.show(frm, null); }
			if (key !== frm.semaforo_key) {
				frm.semaforo_key = key;
				let answer = null;
				try {
					answer = await frappe.xcall("erpnext.erpnext_integrations.semaforo.check", { doc: question }, "POST", { silent: true });
				} catch (e) {
					answer = null;
				}
				if (frm.semaforo_key !== key) return; // the order changed while waiting
				this.show(frm, answer);
			}
			// Prices arrive from the server a moment after the item: look once more.
			if (again) { clearTimeout(frm.semaforo_timer); frm.semaforo_timer = setTimeout(() => this.ask(frm, false), 1500); }
		},

		show(frm, answer) {
			frm.semaforo_answer = answer;
			frm.$wrapper.find(".semaforo-bar").remove();
			if (!answer) return;
			const esc = frappe.utils.escape_html;
			const words = { red: __("Loses money"), yellow: __("At the limit"), green: __("Earns money"), unknown: __("Not known") };
			const lamps = ["red", "yellow", "green"].map((c) => `<i class="${c === answer.light ? "on-" + c : ""}"></i>`).join("");
			const bar = $(`<div class="semaforo-bar" role="status">
				<span class="semaforo-lamps" role="img" aria-label="${esc(words[answer.light] || "")}">${lamps}</span>
				<div><strong>${esc(answer.title)}</strong>${(answer.advice || []).map((t) => `<div>${esc(t)}</div>`).join("")}</div>
				${frappe.boot.semaforo.manager ? `<button type="button" class="btn btn-default btn-xs">${esc(__("Open Semaforo"))}</button>` : ""}
			</div>`);
			bar.find("button").on("click", () => this.open());
			this.style();
			frm.$wrapper.find(".form-layout").first().prepend(bar);
		},

		async open() {
			// The tab opens on the click itself: opened later, the browser would block it.
			const tab = window.open("", "_blank");
			try {
				const url = await frappe.xcall("erpnext.erpnext_integrations.semaforo.open_page");
				if (tab) { tab.opener = null; tab.location = url; } else window.location = url;
			} catch (e) {
				tab?.close();
			}
		},

		confirm(frm) {
			const answer = frm.semaforo_answer;
			if (!frappe.boot.semaforo?.ask || !this.watches(frm) || answer?.light !== "red") return;
			return new Promise((resolve) => {
				let yes = false;
				const d = frappe.confirm(
					`<strong>${frappe.utils.escape_html(answer.title)}</strong><br>${answer.advice.map(frappe.utils.escape_html).join("<br>")}<br><br>${__("Do you want to accept it anyway?")}`,
					() => { yes = true; resolve(); }
				);
				d.on_hide = () => {
					if (yes) return;
					frappe.validated = false;
					frappe.xcall("erpnext.erpnext_integrations.semaforo.refused", { doctype: frm.doctype, name: frm.docname }).catch(() => {});
					resolve();
				};
			});
		},

		style() {
			if (document.getElementById("semaforo-style")) return;
			$(`<style id="semaforo-style">
				.semaforo-bar{display:flex;gap:14px;align-items:center;margin:12px 15px 4px;padding:10px 14px;border:1px solid var(--border-color);border-radius:var(--border-radius-md);background:var(--subtle-fg);color:var(--text-color)}
				.semaforo-bar>div{flex:1;min-width:0}
				.semaforo-bar>button{flex:none;border:1px solid var(--border-color)}
				.semaforo-lamps{display:inline-grid;gap:3px;padding:5px;border-radius:8px;background:#24292e;flex:none}
				.semaforo-lamps i{width:12px;height:12px;border-radius:50%;background:#59636b}
				.semaforo-lamps .on-red{background:#e0303c}.semaforo-lamps .on-yellow{background:#f5b417}.semaforo-lamps .on-green{background:#23a35a}
			</style>`).appendTo(document.head);
		},
	});

	const later = (frm) => erpnext.semaforo.later(frm);
	const row = { item_code: later, qty: later, rate: later, amount: later, warehouse: later, uom: later, discount_percentage: later, discount_amount: later, items_remove: later };
	for (const doctype of ["Quotation", "Sales Order"]) {
		frappe.ui.form.on(doctype, {
			refresh(frm) { frm.semaforo_key = null; erpnext.semaforo.show(frm, null); later(frm); },
			customer: later, party_name: later, company: later, discount_amount: later, additional_discount_percentage: later, shipping_rule: later, taxes_and_charges: later,
			before_submit: (frm) => erpnext.semaforo.confirm(frm),
		});
		frappe.ui.form.on(doctype + " Item", row);
	}
	frappe.ui.form.on("Sales Taxes and Charges", { tax_amount: later, charge_type: later, description: later, taxes_remove: later });
}
