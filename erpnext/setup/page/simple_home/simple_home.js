// Copyright (c) 2026, TiTech Digital and Contributors
// License: GNU General Public License v3. See license.txt

frappe.pages["simple-home"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Simple Mode"), single_column: true });
	page.set_secondary_action(__("Open the full TiTechERP"), () => frappe.set_route("home"));
	wrapper.simple_home = new erpnext.SimpleHome(page);
};

frappe.pages["simple-home"].on_page_show = function (wrapper) {
	wrapper.simple_home && wrapper.simple_home.refresh();
};

frappe.provide("erpnext");

erpnext.SimpleHome = class SimpleHome {
	constructor(page) {
		this.page = page;
		this.body = $(`<div class="simple-home" style="max-width: 860px; margin: 0 auto">
			<p class="text-muted sh-intro" style="margin: 16px 0">${__(
				"Everyday tasks in one place. Nothing is removed: the full TiTechERP is one click away."
			)}</p>
			<div class="sh-summary"></div>
			<div class="sh-groups"></div>
			<p class="text-muted" style="margin-top: 24px"><a href="#" class="sh-full">${__("Open the full TiTechERP")}</a></p>
		</div>`).appendTo(page.main);
		this.body.find(".sh-full").on("click", (e) => {
			e.preventDefault();
			frappe.set_route("home");
		});
		this.body.on("click", ".sh-tile", (e) => {
			e.preventDefault();
			const el = $(e.currentTarget);
			this.open(el.data("kind"), el.data("target"));
		});
	}

	open(kind, target) {
		if (kind === "new") frappe.new_doc(target);
		else if (kind === "list") frappe.set_route("List", target);
		else if (kind === "report") frappe.set_route("query-report", target);
		else if (kind === "page") frappe.set_route(target);
	}

	refresh() {
		frappe.call({
			method: "erpnext.setup.page.simple_home.simple_home.get_shortcuts",
			callback: (r) => this.render_groups(r.message || []),
		});
		this.render_summary();
	}

	render_groups(groups) {
		const esc = frappe.utils.escape_html;
		const html = groups
			.map(
				(g) => `<h5 style="margin: 24px 0 8px">${esc(__(g.group))}</h5>
				<div style="display: flex; flex-wrap: wrap; gap: 12px">${g.items
					.map(
						(i) => `<a href="#" class="sh-tile frappe-card" data-kind="${esc(i.kind)}" data-target="${esc(i.target)}"
							style="display: block; width: 250px; padding: 18px 16px; font-size: 1.05em; text-decoration: none">${esc(__(i.label))}</a>`
					)
					.join("")}</div>`
			)
			.join("");
		this.body.find(".sh-groups").html(html);
	}

	render_summary() {
		const company = frappe.defaults.get_user_default("company");
		const box = this.body.find(".sh-summary").empty();
		if (!company) return;
		frappe.call({
			method: "erpnext.accounts.page.business_answers.business_answers.get_dashboard",
			args: { company },
			silent: true,
			callback: (r) => {
				const cards = (r.message && r.message.cards) || [];
				const pick = (id) => cards.find((c) => c.id === id);
				const lines = ["owe", "late"].map(pick).filter(Boolean).flatMap((c) => c.lines.slice(0, 2));
				if (lines.length) {
					box.html(`<div class="frappe-card" style="padding: 14px 16px">${lines
						.map((l) => `<div>${frappe.utils.escape_html(l)}</div>`)
						.join("")}</div>`);
				}
			},
			error: () => box.empty(),
		});
	}
};
