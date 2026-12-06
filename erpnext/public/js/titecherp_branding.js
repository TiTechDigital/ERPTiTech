const upstreamHelpRoutes = new Set([
	"https://docs.erpnext.com/",
	"https://discuss.frappe.io",
	"https://frappe.io/school?utm_source=in_app",
	"https://github.com/frappe/erpnext/issues",
	"https://frappe.io/support",
]);

const helpItems = [
	{ item_label: "TiTechERP Documentation", route: "/titecherp-guide" },
	{ item_label: "TiTechERP Support", route: "/support" },
];
const navbarSettings = frappe.boot.navbar_settings;
if (navbarSettings?.help_dropdown) {
	navbarSettings.help_dropdown = navbarSettings.help_dropdown.filter(
		(item) => !(item.is_standard && upstreamHelpRoutes.has(item.route))
	);
	for (const item of helpItems) {
		if (!navbarSettings.help_dropdown.some((row) => row.route === item.route)) {
			navbarSettings.help_dropdown.push({ ...item, item_type: "Route" });
		}
	}
}

frappe.ui.toolbar.show_about = function () {
	const dialog = new frappe.ui.Dialog({ title: __("About TiTechERP") });
	const body = $(dialog.body);
	$("<img>", {
		src: "/assets/erpnext/images/titecherp.svg",
		alt: "TiTechERP",
		width: 64,
		height: 64,
	}).appendTo(body);

	$("<p>", { class: "mt-3" })
		.text(__("TiTechERP version {0}", [frappe.boot.titecherp_version]))
		.appendTo(body);

	$("<a>", {
		href: "https://github.com/TiTechDigital/ERPTiTech",
		text: __("Source code and license"),
		target: "_blank",
		rel: "noopener noreferrer",
	}).appendTo(body);

	dialog.show();
	return false;
};

// The framework adds its support action directly to the desktop avatar menu.
const DesktopDropdown = frappe.ui.Dropdown;
if (DesktopDropdown) {
	frappe.ui.Dropdown = class extends DesktopDropdown {
		constructor(options = {}) {
			if (options.trigger?.is?.(".desktop-avatar") && Array.isArray(options.options)) {
				options = {
					...options,
					options: options.options.map((row) =>
						row.icon === "life-buoy" && row.label === __("Frappe Support")
							? { label: __("TiTechERP Support"), icon: row.icon, href: "/support" }
							: row
					),
				};
			}
			super(options);
		}
	};
}
