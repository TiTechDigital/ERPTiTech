// Invito a provare la modalita' semplice, in cima alla home del sistema completo.
// Non toglie e non nasconde nulla: e' solo un avviso che si puo' chiudere; la modalita' semplice
// resta raggiungibile dal menu della home.
(function () {
	const KEY = "titech_simple_mode_banner_dismissed";

	function show() {
		const route = frappe.get_route ? frappe.get_route() : [];
		const r0 = String(route[0] || "").toLowerCase();
		const r1 = String(route[1] || "").toLowerCase();
		if (!(r0 === "home" || (r0 === "workspaces" && r1 === "home"))) return;
		if (localStorage.getItem(KEY)) return;
		const target = $('.page-container[data-page-route="Workspaces"]:visible .layout-main-section, .layout-main-section:visible').first();
		if (!target.length || target.find(".titech-simple-banner").length) return;
		const banner = $(`<div class="titech-simple-banner frappe-card" style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 12px 16px; margin-bottom: 16px">
			<div style="flex: 1; min-width: 220px"><strong>${__("Small business? Try the simple screen")}</strong><br>
			<span class="text-muted">${__("Fewer menus, only the everyday tasks. Everything stays here, nothing is removed.")}</span></div>
			<button class="btn btn-primary btn-sm tsb-go">${__("Open Simple Mode")}</button>
			<button class="btn btn-default btn-sm tsb-close">${__("No, thanks")}</button>
		</div>`);
		banner.find(".tsb-go").on("click", () => frappe.set_route("simple-home"));
		banner.find(".tsb-close").on("click", () => {
			localStorage.setItem(KEY, "1");
			banner.remove();
		});
		target.prepend(banner);
	}

	$(document).on("startup", () => {
		frappe.router.on("change", () => setTimeout(show, 400));
		setTimeout(show, 1200);
	});
})();
