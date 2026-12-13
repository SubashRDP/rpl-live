// Copyright (c) 2026, Raindrop and contributors
// For license information, please see license.txt

const PLS_METHOD = "rpl_live.rpl_live.report.party_ledger_summary.party_ledger_summary";

function pls_has_required_filters(filters) {
	if (!filters.company || !filters.from_date || !filters.to_date) {
		frappe.msgprint(__("Please set Company, From Date and To Date"));
		return false;
	}
	return true;
}

frappe.query_reports["Party Ledger Summary"] = {
	filters: [
		{
			fieldname: "report_type",
			label: __("Report Type"),
			fieldtype: "Select",
			options: "Super Summary\nGroup Wise",
			default: "Super Summary",
			reqd: 1,
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "party_type",
			label: __("Party Type"),
			fieldtype: "Select",
			options: "Customer\nSupplier",
			default: "Customer",
			reqd: 1,
			on_change() {
				// Groups and parties belong to one party type, so clear them on change.
				frappe.query_report.set_filter_value({ party_group: [], party: [] });
			},
		},
		{
			fieldname: "party_group",
			label: __("Party Group"),
			fieldtype: "MultiSelectList",
			get_data(txt) {
				return frappe
					.call({
						method: `${PLS_METHOD}.get_party_groups`,
						args: { party_type: frappe.query_report.get_filter_value("party_type"), txt },
					})
					.then((r) => r.message || []);
			},
		},
		{
			fieldname: "party",
			label: __("Party"),
			fieldtype: "MultiSelectList",
			get_data(txt) {
				return frappe
					.call({
						method: `${PLS_METHOD}.get_parties`,
						args: { party_type: frappe.query_report.get_filter_value("party_type"), txt },
					})
					.then((r) => r.message || []);
			},
		},
		{
			// Empty by default: every party account counts.
			fieldname: "account",
			label: __("Account"),
			fieldtype: "MultiSelectList",
			get_data(txt) {
				const company = frappe.query_report.get_filter_value("company");
				if (!company) return [];
				return frappe
					.call({
						method: `${PLS_METHOD}.get_report_accounts`,
						args: { company, party_type: frappe.query_report.get_filter_value("party_type"), txt },
					})
					.then((r) => r.message || []);
			},
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.month_start(),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "show_zero_balance",
			label: __("Show Zero Balance"),
			fieldtype: "Check",
			default: 0,
		},
		{
			// Blank = all; DB = only debit closing; CR = only credit closing.
			fieldname: "closing_drcr",
			label: __("Closing DB/CR"),
			fieldtype: "Select",
			options: "\nDB\nCR",
			default: "",
		},
	],

	get_datatable_options(options) {
		// A leading Sr No column, so the Customer Code inline filter works (it fails on column 0).
		return Object.assign(options, { serialNoColumn: true });
	},

	after_datatable_render(dt) {
		// Show the inline column search boxes without pressing Ctrl+Shift+F.
		if (dt && dt.columnmanager && !dt.columnmanager.isFilterShown) {
			dt.columnmanager.toggleFilter(true);
		}
	},

	onload(report) {
		report.export_report = () => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!pls_has_required_filters(filters)) return;
			window.open(`/api/method/${PLS_METHOD}.export_xlsx?filters=` + encodeURIComponent(JSON.stringify(filters)));
		};

		report.page.add_inner_button(__("Download PDF"), () => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!pls_has_required_filters(filters)) return;
			window.open(`/api/method/${PLS_METHOD}.download_pdf?filters=` + encodeURIComponent(JSON.stringify(filters)));
		});

		// Print opens the same PDF as Download PDF, in the tab.
		report.print_report = (settings) => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!pls_has_required_filters(filters)) return;
			const orientation = (settings && settings.orientation) || "Portrait";
			window.open(
				`/api/method/${PLS_METHOD}.download_pdf?view=1&orientation=` +
					encodeURIComponent(orientation) +
					"&filters=" +
					encodeURIComponent(JSON.stringify(filters))
			);
		};
	},

	formatter(value, row, column, data, default_formatter) {
		if (!data) return default_formatter(value, row, column, data);
		const fieldname = column.fieldname;
		const is_label_row = data.is_group_header || data.is_group_total || data.is_grand_total;

		if (fieldname === "party") {
			if (is_label_row) return value ? `<b>${frappe.utils.escape_html(value)}</b>` : "";
			if (!value) return "";
			const party_type = frappe.query_report.get_filter_value("party_type") || "Customer";
			return `<a href="/app/${frappe.router.slug(party_type)}/${encodeURIComponent(value)}" target="_blank">${frappe.utils.escape_html(value)}</a>`;
		}

		if (["opening", "debit", "credit", "closing"].includes(fieldname)) {
			if (data.is_group_header) return "";
			let out;
			if (fieldname === "opening" || fieldname === "closing") {
				const amount = flt(value);
				out = `${format_number(Math.abs(amount), null, 2)} ${amount >= 0 ? "DB" : "CR"}`;
			} else {
				out = format_number(flt(value), null, 2);
			}
			return data.bold ? `<b>${out}</b>` : out;
		}

		const out = default_formatter(value, row, column, data);
		return data.bold && value ? `<b>${out}</b>` : out;
	},
};
