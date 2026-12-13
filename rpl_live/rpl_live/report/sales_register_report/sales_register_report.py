# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""IRD Sales Book (बिक्री खाता) and Sales Return Book (बिक्री फिर्ता खाता), in NPR.

One row per submitted Sales Invoice:
- Export: the customer's territory is set and is not Nepal (empty counts as Nepal).
  Export country = the invoice's or the customer's address country, else the territory.
- Taxable: the invoice has VAT; value = net total, VAT = VAT tax rows.
- Tax free: no VAT on the invoice.
Total = rounded total when rounding is on, else grand total.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from rpl_live.custom_code.reports.common import (
	as_list,
	bs,
	invoice_total,
	parse_filters,
	register_columns,
	register_pdf,
	register_xlsx,
	total_row,
	vat_by_invoice,
)

SALES_GROUPS = {"bijak": "बीजक", "taxable": "करयोग्य बिक्री", "export": "निकासी"}
RETURN_GROUPS = {"bijak": "बीजक", "taxable": "करयोग्य फिर्ता"}

# (fieldname, group, Nepali label, fieldtype, width)
SALES_FIELDS = [
	("miti", "bijak", "मिति", "Data", 100),
	("bill_no", "bijak", "बीजक नम्बर", "Data", 170),
	("customer", "bijak", "खरिदकर्ताको नाम", "Data", 200),
	("vat_number", "bijak", "खरिदकर्ताको स्थायी लेखा नम्बर", "Data", 140),
	("total_sales", None, "जम्मा बिक्री / निकासी (रु)", "Currency", 140),
	("tax_free_sale", None, "स्थानीय कर छुटको बिक्री मूल्य (रु)", "Currency", 150),
	("taxable_sales", "taxable", "मूल्य (रु)", "Currency", 120),
	("vat", "taxable", "कर (रु)", "Currency", 110),
	("export_npr", "export", "निकासी गरेको वस्तु वा सेवाको मूल्य (रु)", "Currency", 150),
	("export_country", "export", "निकासी गरेको देश", "Data", 120),
	("export_declaration_no", "export", "निकासी प्रज्ञापनपत्र नम्बर", "Data", 130),
	("export_declaration_miti", "export", "निकासी प्रज्ञापनपत्र मिति", "Data", 120),
]
RETURN_FIELDS = [
	("miti", "bijak", "मिति", "Data", 100),
	("bill_no", "bijak", "बीजक नम्बर", "Data", 170),
	("customer", "bijak", "खरिदकर्ताको नाम", "Data", 200),
	("vat_number", "bijak", "खरिदकर्ताको स्थायी लेखा नम्बर", "Data", 140),
	("item_description", None, "वस्तु वा सेवाको नाम", "Data", 200),
	("qty", None, "वस्तु वा सेवाको परिमाण", "Float", 100),
	("uom", None, "वस्तु वा सेवाको एकाई", "Data", 90),
	("total_sales", None, "जम्मा फिर्ता (रु)", "Currency", 130),
	("tax_free_sale", None, "स्थानीय कर छुटको फिर्ता मूल्य (रु)", "Currency", 150),
	("taxable_sales", "taxable", "मूल्य (रु)", "Currency", 120),
	("vat", "taxable", "कर (रु)", "Currency", 110),
]
AMOUNT_FIELDS = ["total_sales", "tax_free_sale", "taxable_sales", "vat", "export_npr"]


def _layout(filters):
	"""Title, fields and groups of the book that the filters ask for."""
	if cint(filters.get("is_return")):
		return "बिक्री फिर्ता खाता", RETURN_FIELDS, RETURN_GROUPS
	return "बिक्री खाता", SALES_FIELDS, SALES_GROUPS


def execute(filters=None):
	filters = frappe._dict(filters or {})
	_title, fields, _groups = _layout(filters)
	columns = register_columns(fields)
	if not (filters.company and filters.from_date and filters.to_date):
		return columns, []

	if cint(filters.is_return):
		# Return book: returns only, shown as positive amounts.
		returns = get_rows(filters, is_return=1)
		for row in returns:
			for field in AMOUNT_FIELDS + ["qty"]:
				row[field] = abs(flt(row.get(field)))
		if not returns:
			return columns, []
		return columns, returns + [total_row("bill_no", _("Total"), returns, AMOUNT_FIELDS)]

	# Sales book: sales, Sales Total, then the returns (negative, as stored),
	# Sales Return Total, and the net Total.
	sales = get_rows(filters, is_return=0)
	returns = get_rows(filters, is_return=1)
	if not sales and not returns:
		return columns, []
	data = sales + [total_row("bill_no", _("Sales Total"), sales, AMOUNT_FIELDS)]
	if returns:
		# Amounts are None, not missing: the desk prints a missing amount as 0.00.
		label_row = {"bill_no": _("Sales Return"), "bold": 1}
		label_row.update({field: None for field in AMOUNT_FIELDS})
		data.append(label_row)
		data.extend(returns)
	data.append(total_row("bill_no", _("Sales Return Total"), returns, AMOUNT_FIELDS))
	data.append(total_row("bill_no", _("Total"), sales + returns, AMOUNT_FIELDS))
	return columns, data


def get_rows(filters, is_return):
	conditions = ["si.docstatus = 1", "si.is_return = %(is_return)s", "si.company = %(company)s",
		"si.posting_date BETWEEN %(from_date)s AND %(to_date)s"]
	params = {"is_return": is_return, "company": filters.company,
		"from_date": filters.from_date, "to_date": filters.to_date}
	customers = as_list(filters.customer)
	if customers:
		conditions.append("si.customer IN %(customers)s")
		params["customers"] = tuple(customers)

	invoices = frappe.db.sql(
		"""SELECT si.name, si.posting_date, si.customer_name, si.base_net_total, si.base_grand_total,
			si.base_rounded_total, si.disable_rounded_total,
			c.tax_id, c.territory, COALESCE(addr.country, primary_addr.country) AS address_country
		FROM `tabSales Invoice` si
		JOIN `tabCustomer` c ON c.name = si.customer
		LEFT JOIN `tabAddress` addr ON addr.name = si.customer_address
		LEFT JOIN `tabAddress` primary_addr ON primary_addr.name = c.customer_primary_address
		WHERE {0}
		ORDER BY si.posting_date, si.name""".format(" AND ".join(conditions)),
		params, as_dict=True,
	)
	if not invoices:
		return []
	names = [invoice.name for invoice in invoices]
	vat = vat_by_invoice("Sales Invoice", names)
	items = _item_summary(names) if is_return else {}

	rows = []
	for invoice in invoices:
		net, invoice_vat = flt(invoice.base_net_total, 2), vat.get(invoice.name, 0)
		is_export = (invoice.territory or "Nepal") != "Nepal"
		row = {
			"si_name": invoice.name,
			"date": invoice.posting_date,
			"miti": bs(invoice.posting_date),
			"bill_no": invoice.name,
			"customer": invoice.customer_name,
			"vat_number": invoice.tax_id or "",
			"total_sales": invoice_total(invoice),
			"tax_free_sale": 0.0,
			"taxable_sales": 0.0,
			"vat": invoice_vat,
			"export_npr": 0.0,
		}
		if is_export:
			row["export_npr"] = net
			row["export_country"] = invoice.address_country or invoice.territory
		elif invoice_vat:
			row["taxable_sales"] = net
		else:
			row["tax_free_sale"] = net
		row.update(items.get(invoice.name, {}))
		rows.append(row)
	return rows


def _item_summary(names):
	"""Item names, total qty and UOMs per invoice (for the Return book)."""
	summary = {}
	for row in frappe.db.sql(
		"""SELECT parent, GROUP_CONCAT(DISTINCT item_name SEPARATOR ', ') AS item_description,
			SUM(qty) AS qty, GROUP_CONCAT(DISTINCT uom SEPARATOR ', ') AS uom
		FROM `tabSales Invoice Item` WHERE parent IN %(names)s GROUP BY parent""",
		{"names": tuple(names)}, as_dict=True,
	):
		summary[row.parent] = {"item_description": row.item_description, "qty": flt(row.qty), "uom": row.uom}
	return summary


@frappe.whitelist()
def download_pdf(filters, orientation=None, view=None):
	filters = parse_filters(filters)
	title, fields, groups = _layout(filters)
	_, data = execute(filters)
	register_pdf(title, filters, fields, groups, data, orientation, view, "sales_register.pdf")


@frappe.whitelist()
def download_excel(filters):
	filters = parse_filters(filters)
	title, fields, groups = _layout(filters)
	_, data = execute(filters)
	register_xlsx(title, filters, fields, groups, data, "sales_register.xlsx")
