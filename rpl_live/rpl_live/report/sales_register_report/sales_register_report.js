// Copyright (c) 2026, Raindrop and contributors
// For license information, please see license.txt

const SRR_METHOD = "rpl_live.rpl_live.report.sales_register_report.sales_register_report";

function srr_filters_ready(filters) {
	if (!filters.company || !filters.from_date || !filters.to_date) {
		frappe.msgprint(__("Please set Company, From Date and To Date"));
		return false;
	}
	return true;
}

frappe.query_reports["Sales Register Report"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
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
			fieldname: "customer",
			label: __("Customer"),
			fieldtype: "MultiSelectList",
			get_data(txt) {
				return frappe.db.get_link_options("Customer", txt);
			},
		},
		{
			// Unticked: Sales Book (sales, then returns). Ticked: Sales Return Book only.
			fieldname: "is_return",
			label: __("Is Return"),
			fieldtype: "Check",
			default: 0,
		},
	],

	onload(report) {
		// Excel with the IRD heading and merged group headers (the stock export is flat).
		report.export_report = () => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!srr_filters_ready(filters)) return;
			window.open(`/api/method/${SRR_METHOD}.download_excel?filters=` + encodeURIComponent(JSON.stringify(filters)));
		};

		report.page.add_inner_button(__("Download PDF"), () => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!srr_filters_ready(filters)) return;
			window.open(`/api/method/${SRR_METHOD}.download_pdf?filters=` + encodeURIComponent(JSON.stringify(filters)));
		});

		// Print opens the same PDF as Download PDF, in the tab.
		report.print_report = (settings) => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!srr_filters_ready(filters)) return;
			const orientation = (settings && settings.orientation) || "Landscape";
			window.open(
				`/api/method/${SRR_METHOD}.download_pdf?view=1&orientation=` +
					encodeURIComponent(orientation) +
					"&filters=" +
					encodeURIComponent(JSON.stringify(filters))
			);
		};
	},

	formatter(value, row, column, data, default_formatter) {
		if (!data) return default_formatter(value, row, column, data);
		// Bill No opens the Sales Invoice.
		if (column.fieldname === "bill_no" && data.si_name) {
			return `<a href="/app/sales-invoice/${encodeURIComponent(data.si_name)}" target="_blank">${frappe.utils.escape_html(value || "")}</a>`;
		}
		// The "Sales Return" label row has no amounts.
		if (column.fieldtype === "Currency" && (value === null || value === undefined)) return "";
		const out = default_formatter(value, row, column, data);
		return data.bold ? `<b>${out}</b>` : out;
	},
};
