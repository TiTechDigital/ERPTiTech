// Copyright (c) 2026, TiTech Digital and Contributors
// License: GNU General Public License v3. See license.txt

frappe.pages["semaforo"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Semaforo"), single_column: true });
	const body = $(`<div style="max-width:640px;padding:28px 15px">
		<h3>${__("Which orders and customers really earn money")}</h3>
		<p class="text-muted">${__("Semaforo counts the goods, the warehouse work, the courier, the returns and the wait to be paid.")}</p>
		<p style="margin-top:20px"></p></div>`).appendTo(page.main);
	const connected = !!frappe.boot.semaforo;
	const button = $(`<button type="button" class="btn btn-primary">${connected ? __("Open Semaforo") : __("Connect Semaforo")}</button>`).appendTo(body.find("p").last());
	button.on("click", () => (connected ? frappe.require("/assets/erpnext/js/semaforo_light.js", () => erpnext.semaforo.open()) : frappe.set_route("Form", "Semaforo Settings")));
};
