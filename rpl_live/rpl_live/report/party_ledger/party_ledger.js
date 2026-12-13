frappe.query_reports["Party Ledger"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company"), reqd: 1 },
		{ fieldname: "party_type", label: __("Party Type"), fieldtype: "MultiSelectList", default: ["Customer"], get_data(txt) { return ["Customer", "Supplier"].filter(value => value.toLowerCase().includes((txt || "").toLowerCase())).map(value => ({ value, label: __(value), description: "" })); }, on_change() {
			// Clear Party with the control's own Clear All: set_filter_value("party", []) empties the
			// value but keeps the old picks inside the dropdown, so they stay stuck at the top of the list.
			const party = frappe.query_report.get_filter("party");
			if (party && party.clear_all_selections) party.clear_all_selections();
			else frappe.query_report.set_filter_value("party", []);
		} },
		{ fieldname: "party", label: __("Party Name"), fieldtype: "MultiSelectList", get_data(txt) { return frappe.call({ method: "rpl_live.rpl_live.report.party_ledger.party_ledger.get_parties", args: { party_type: frappe.query_report.get_filter_value("party_type"), txt } }).then(r => r.message || []); } },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start(), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "account", label: __("Account"), fieldtype: "MultiSelectList", options: "Account", get_data(txt) { return frappe.db.get_link_options("Account", txt, { company: frappe.query_report.get_filter_value("company") }); } },
		{ fieldname: "show_balance", label: __("Show Balance"), fieldtype: "Check", default: 1 },
		{ fieldname: "show_remarks", label: __("Show Remarks"), fieldtype: "Check", default: 0, on_change() { frappe.query_report.refresh(); } },
		{ fieldname: "detailed_mapping", label: __("Detailed Mapping"), fieldtype: "Check", default: 0, on_change() { frappe.query_report.refresh(); } },
		{ fieldname: "merge_party", label: __("Merge Party"), fieldtype: "Check", default: 0 },
	],
	get_datatable_options(options) { return Object.assign(options, { serialNoColumn: false, freezeColumnsTo: 2 }); },
	onload(report) {
		report.page.add_inner_button(__("Download PDF"), () => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!filters.company || !filters.from_date || !filters.to_date) return frappe.msgprint(__("Please set Company, From Date and To Date"));
			window.open("/api/method/rpl_live.rpl_live.report.party_ledger.party_ledger.download_pdf?filters=" + encodeURIComponent(JSON.stringify(filters)));
		});
		report.print_report = (settings) => {
			const filters = frappe.query_report.get_filter_values(true);
			if (!filters.company || !filters.from_date || !filters.to_date) return frappe.msgprint(__("Please set Company, From Date and To Date"));
			const orientation = (settings && settings.orientation) || "Landscape";
			window.open("/api/method/rpl_live.rpl_live.report.party_ledger.party_ledger.download_pdf?view=1&orientation=" + encodeURIComponent(orientation) + "&filters=" + encodeURIComponent(JSON.stringify(filters)));
		};
	},
	formatter(value, row, column, data, default_formatter) {
		if (!data) return default_formatter(value, row, column, data);
		if (data.is_party_header) return column.fieldname === "description" ? frappe.utils.escape_html(value || "") : "";
		if (["detail_qty", "detail_uom", "detail_rate", "detail_amount"].includes(column.fieldname) && !data.is_detail) return "";
		if (data.is_detail && !["voucher_no", "description", "detail_qty", "detail_uom", "detail_rate", "detail_amount"].includes(column.fieldname)) return "";
		if (column.fieldname === "balance" && !data.is_summary && !frappe.query_report.get_filter_value("show_balance")) return "";
		if (column.fieldname === "balance" && value !== null && value !== undefined && value !== "") {
			return `${format_number(Math.abs(flt(value)), null, 2)} ${flt(value) >= 0 ? "DB" : "CR"}`;
		}
		if (column.fieldname === "voucher_no" && data.voucher_type && value) {
			return `<a href="/app/${frappe.router.slug(data.voucher_type)}/${encodeURIComponent(data.voucher_link || value)}" target="_blank">${frappe.utils.escape_html(value)}</a>`;
		}
		value = default_formatter(value, row, column, data);
		return data.bold ? `<strong>${value}</strong>` : value;
	},
};
