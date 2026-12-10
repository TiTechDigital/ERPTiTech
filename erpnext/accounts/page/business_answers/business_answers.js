// Copyright (c) 2026, TiTech Digital and Contributors
// License: GNU General Public License v3. See license.txt

frappe.pages["business-answers"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __("Business Answers"), single_column: true });
	wrapper.business_answers = new erpnext.BusinessAnswers(wrapper);
	frappe.breadcrumbs.add("Accounts");
};

erpnext.BusinessAnswers = class BusinessAnswers {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.page = wrapper.page;
		this.setup();
		this.refresh();
	}

	setup() {
		const me = this;
		this.company = this.page.add_field({
			fieldtype: "Link", fieldname: "company", options: "Company", label: __("Company"), reqd: 1,
			default: frappe.defaults.get_user_default("company"), change: () => me.refresh(),
		});
		this.from_date = this.page.add_field({
			fieldtype: "Date", fieldname: "from_date", label: __("From Date"),
			default: frappe.datetime.add_days(frappe.datetime.get_today(), -29), change: () => me.refresh(),
		});
		this.to_date = this.page.add_field({
			fieldtype: "Date", fieldname: "to_date", label: __("To Date"),
			default: frappe.datetime.get_today(), change: () => me.refresh(),
		});
		this.page.set_primary_action(__("Refresh"), () => me.refresh(), "refresh");

		this.body = $(`
			<div class="business-answers" style="max-width: 960px">
				<form class="ba-ask form-inline" style="margin: 12px 0">
					<input type="text" class="form-control ba-question" maxlength="300" style="width: 70%"
						placeholder="${frappe.utils.escape_html(__("Ask in plain words, e.g. what do I owe?"))}">
					<button type="submit" class="btn btn-primary btn-sm">${__("Ask")}</button>
				</form>
				<div class="ba-suggestions text-muted" style="margin-bottom: 12px"></div>
				<div class="ba-answer"></div>
				<div class="ba-cards"></div>
			</div>`).appendTo(this.page.main);

		this.body.find(".ba-ask").on("submit", (e) => {
			e.preventDefault();
			me.ask(me.body.find(".ba-question").val());
		});
		this.body.on("click", ".ba-suggestion", function (e) {
			e.preventDefault();
			const q = $(this).text();
			me.body.find(".ba-question").val(q);
			me.ask(q);
		});
	}

	args() {
		return {
			company: this.company.get_value(),
			from_date: this.from_date.get_value(),
			to_date: this.to_date.get_value(),
		};
	}

	refresh() {
		const args = this.args();
		if (!args.company) return;
		this.body.find(".ba-cards").html(`<p class="text-muted">${__("Loading...")}</p>`);
		frappe.call({
			method: "erpnext.accounts.page.business_answers.business_answers.get_dashboard",
			args,
			callback: (r) => {
				const d = r.message;
				this.currency = d.currency;
				this.render_suggestions(d.suggestions);
				this.body.find(".ba-cards").html(d.cards.map((c) => this.card(c)).join(""));
			},
			error: () => this.body.find(".ba-cards").empty(),
		});
	}

	ask(question) {
		question = (question || "").trim();
		const box = this.body.find(".ba-answer");
		if (!question) return box.empty();
		frappe.call({
			method: "erpnext.accounts.page.business_answers.business_answers.ask",
			args: { ...this.args(), question },
			callback: (r) => {
				const d = r.message;
				this.currency = d.currency || this.currency;
				if (!d.understood) {
					box.html(`<div class="alert alert-warning">${frappe.utils.escape_html(d.message)}<br>${this.suggestion_links(d.suggestions)}</div>`);
				} else {
					box.html(d.answers.map((c) => this.card(c, true)).join(""));
				}
			},
		});
	}

	render_suggestions(list) {
		this.body.find(".ba-suggestions").html(this.suggestion_links(list));
	}

	suggestion_links(list) {
		return (list || []).map((s) => `<a href="#" class="ba-suggestion" style="margin-right: 12px">${frappe.utils.escape_html(s)}</a>`).join("");
	}

	card(c, highlight) {
		const esc = frappe.utils.escape_html;
		const lines = c.lines.map((l) => `<p style="margin: 4px 0; font-size: 1.05em">${esc(l)}</p>`).join("");
		return `<div class="frappe-card" style="margin: 0 0 16px; padding: 16px ${highlight ? "; border-left: 4px solid var(--primary)" : ""}">
			<h5 style="margin-top: 0">${esc(c.title)}</h5>${lines}${this.details(c)}</div>`;
	}

	details(c) {
		const d = c.details || {};
		if (c.id === "owe" || c.id === "owed") return this.parties(d.parties) + this.buckets(d.buckets);
		if (c.id === "late") {
			return this.parties(d.receivable.parties, __("Customers")) + this.parties(d.payable.parties, __("Suppliers"));
		}
		if (c.id === "selling") return this.items(d.items, __("Items")) + this.items(d.customers, __("Customers"));
		return "";
	}

	table(head, rows) {
		if (!rows.length) return "";
		return `<table class="table table-sm" style="margin-top: 8px"><thead><tr>${head.map((h) => `<th>${frappe.utils.escape_html(h)}</th>`).join("")}</tr></thead>
			<tbody>${rows.map((r) => `<tr>${r.map((v) => `<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
	}

	money(v) {
		return format_currency(v, this.currency);
	}

	parties(list, label) {
		const esc = frappe.utils.escape_html;
		return this.table(
			[label || __("Party"), __("Total"), __("Overdue"), __("Max days late")],
			(list || []).map((p) => [esc(p.party), this.money(p.total), p.overdue ? this.money(p.overdue) : "", p.max_days_late || ""])
		);
	}

	buckets(list) {
		const rows = (list || []).filter((b) => b.docs).map((b) => [b.to ? `${b.from}-${b.to} ${__("days")}` : `> ${b.from - 1} ${__("days")}`, this.money(b.amount), b.docs]);
		return this.table([__("Days late"), __("Amount"), __("Documents")], rows);
	}

	items(list, label) {
		const esc = frappe.utils.escape_html;
		return this.table(
			[label, __("Amount"), __("Share"), __("vs previous period")],
			(list || []).map((i) => [esc(i.name), this.money(i.amount), i.share_pct == null ? "" : `${i.share_pct}%`, i.change_pct == null ? __("new") : `${i.change_pct > 0 ? "+" : ""}${i.change_pct}%`])
		);
	}
};
