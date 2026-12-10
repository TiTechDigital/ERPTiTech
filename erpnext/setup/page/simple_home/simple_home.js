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
	static ICONS = {
		"file-plus":
			'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M12 18v-6"/><path d="M9 15h6"/>',
		message:
			'<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8"/><path d="M8 13h5"/>',
		users:
			'<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
		truck:
			'<path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/>',
		wallet:
			'<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
		chart: '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
		package:
			'<path d="M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z"/><path d="M12 22V12"/><path d="m3.3 7 8.7 5 8.7-5"/>',
		layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/>',
		book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
	};

	constructor(page) {
		this.page = page;
		this.add_styles();
		this.body = $(`<div class="simple-home">
			<p class="sh-intro">${__("Everyday tasks in one place. Nothing is removed: the full TiTechERP is one click away.")}</p>
			<section class="sh-status" hidden aria-live="polite"></section>
			<div class="sh-groups"></div>
			<p class="sh-foot"><a href="#" class="sh-full">${__("Open the full TiTechERP")}</a></p>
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

	add_styles() {
		if ($("#simple-home-style").length) return;
		$(`<style id="simple-home-style">
			.simple-home { max-width: 960px; margin: 0 auto; padding: 4px 16px 40px; }
			.simple-home .sh-intro { margin: 14px 0 20px; color: var(--text-muted); }
			.simple-home .sh-status { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 8px; padding: 14px 16px;
				border: 1px solid var(--border-color); border-left: 4px solid var(--primary); border-radius: 12px; background: var(--card-bg); }
			.simple-home .sh-status[hidden] { display: none; }
			.simple-home .sh-status__lines { flex: 1; min-width: 0; line-height: 1.5; }
			.simple-home .sh-status__lines div + div { margin-top: 2px; color: var(--text-muted); }
			.simple-home .sh-status__more { white-space: nowrap; font-weight: 500; }
			.simple-home .sh-group-title { margin: 28px 0 10px; font-size: 12px; font-weight: 600; letter-spacing: .06em;
				text-transform: uppercase; color: var(--text-muted); }
			.simple-home .sh-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
			@media (min-width: 640px) { .simple-home .sh-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
			@media (min-width: 992px) { .simple-home .sh-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
			.simple-home .sh-tile { display: flex; flex-direction: column; justify-content: space-between; gap: 14px; min-height: 104px;
				padding: 16px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg);
				color: var(--text-color); text-decoration: none; transition: border-color .15s, box-shadow .15s, transform .15s; }
			.simple-home .sh-tile:hover { border-color: var(--primary); box-shadow: var(--shadow-sm); text-decoration: none; }
			.simple-home .sh-tile:active { transform: scale(.985); }
			.simple-home .sh-tile:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
			.simple-home .sh-ico { display: inline-flex; align-items: center; justify-content: center; width: 40px; height: 40px;
				border-radius: 10px; background: var(--control-bg); color: var(--primary); }
			.simple-home .sh-ico svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 1.8;
				stroke-linecap: round; stroke-linejoin: round; }
			.simple-home .sh-label { font-weight: 600; line-height: 1.3; }
			.simple-home .sh-foot { margin-top: 32px; color: var(--text-muted); }
		</style>`).appendTo(document.head);
	}

	open(kind, target) {
		if (kind === "new") frappe.new_doc(target);
		else if (kind === "list") frappe.set_route("List", target);
		else if (kind === "report") frappe.set_route("query-report", target);
		else if (kind === "page") frappe.set_route(target);
		else if (kind === "url" && String(target).startsWith("/")) window.open(target, "_blank", "noopener");
	}

	refresh() {
		frappe.call({
			method: "erpnext.setup.page.simple_home.simple_home.get_shortcuts",
			callback: (r) => this.render_groups(r.message || []),
		});
		this.render_summary();
	}

	icon(name) {
		const paths = erpnext.SimpleHome.ICONS[name] || erpnext.SimpleHome.ICONS.file;
		return paths ? `<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>` : "";
	}

	render_groups(groups) {
		const esc = frappe.utils.escape_html;
		const html = groups
			.map(
				(g) => `<section class="sh-group">
					<h2 class="sh-group-title">${esc(__(g.group))}</h2>
					<div class="sh-grid">${g.items
						.map(
							(i) => `<a href="#" class="sh-tile" data-kind="${esc(i.kind)}" data-target="${esc(i.target)}">
								<span class="sh-ico">${this.icon(i.icon)}</span>
								<span class="sh-label">${esc(__(i.label))}</span>
							</a>`
						)
						.join("")}</div>
				</section>`
			)
			.join("");
		this.body.find(".sh-groups").html(html);
	}

	render_summary() {
		const company = frappe.defaults.get_user_default("company");
		const box = this.body.find(".sh-status").attr("hidden", true).empty();
		if (!company) return;
		frappe.call({
			method: "erpnext.accounts.page.business_answers.business_answers.get_dashboard",
			args: { company },
			silent: true,
			callback: (r) => {
				const cards = (r.message && r.message.cards) || [];
				const pick = (id) => cards.find((c) => c.id === id);
				const lines = ["owe", "late"].map(pick).filter(Boolean).flatMap((c) => c.lines.slice(0, 2));
				if (!lines.length) return;
				const esc = frappe.utils.escape_html;
				box.html(`<div class="sh-status__lines">${lines.map((l) => `<div>${esc(l)}</div>`).join("")}</div>
					<a href="#" class="sh-status__more">${__("Details")}</a>`).attr("hidden", false);
				box.find(".sh-status__more").on("click", (e) => {
					e.preventDefault();
					frappe.set_route("business-answers");
				});
			},
			error: () => box.attr("hidden", true).empty(),
		});
	}
};
