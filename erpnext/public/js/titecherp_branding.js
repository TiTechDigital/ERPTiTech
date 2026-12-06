const upstreamHelpRoutes = new Set([
	"https://docs.erpnext.com/",
	"https://discuss.frappe.io",
	"https://frappe.io/school?utm_source=in_app",
	"https://github.com/frappe/erpnext/issues",
	"https://frappe.io/support",
]);

const navbarSettings = frappe.boot.navbar_settings;
if (navbarSettings?.help_dropdown) {
	navbarSettings.help_dropdown = navbarSettings.help_dropdown.filter(
		(item) => !(item.is_standard && upstreamHelpRoutes.has(item.route))
	);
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
					options: options.options.filter(
						(row) => !(row.icon === "life-buoy" && row.label === __("Frappe Support"))
					),
				};
			}
			super(options);
		}
	};
}
