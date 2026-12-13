# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""IRD Purchase Book (खरिद खाता) and Purchase Return Book (खरिद फिर्ता खाता), in NPR.

One row per submitted Purchase Invoice:
- Import: the supplier's country is set and is not Nepal.
- Capital: the part of the invoice on items ticked Is Fixed Asset.
- Taxable value: the net total when VAT is 13% of it; when VAT is an "Actual"
  amount on only part of the bill, the value is VAT / 13% and the rest is tax free.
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

VAT_RATE = 0.13

PURCHASE_GROUPS = {
	"bijak": "बीजक / प्रज्ञापनपत्र नम्बर",
	"txp": "करयोग्य खरिद (पूंजीगत बाहेक)",
	"tim": "करयोग्य पैठारी (पूंजीगत बाहेक)",
	"cap": "पूंजीगत करयोग्य खरिद/पैठारी",
}
RETURN_GROUPS = {
	"bijak": "बीजक / प्रज्ञापनपत्र नम्बर",
	"txp": "करयोग्य फिर्ता (पूंजीगत बाहेक)",
	"tim": "करयोग्य पैठारी फिर्ता (पूंजीगत बाहेक)",
	"cap": "पूंजीगत करयोग्य फिर्ता",
}

# (fieldname, group, Nepali label, fieldtype, width)
_BILL_FIELDS = [
	("miti", None, "मिति", "Data", 100),
	("voucher_no", "bijak", "बीजक नं.", "Data", 160),
	("pragyanpatra_no", "bijak", "प्रज्ञापनपत्र नं.", "Data", 110),
	("supplier_name", "bijak", "आपूर्तिकर्ताको नाम", "Data", 200),
	("vat_number", "bijak", "आपूर्तिकर्ताको स्थायी लेखा नम्बर", "Data", 140),
]
_AMOUNT_COLUMNS = [
	("taxable_purchase", "txp", "मूल्य (रु)", "Currency", 120),
	("vat", "txp", "कर (रु)", "Currency", 110),
	("taxable_import", "tim", "मूल्य (रु)", "Currency", 120),
	("import_vat", "tim", "कर (रु)", "Currency", 110),
	("capitalized_purchase", "cap", "मूल्य (रु)", "Currency", 120),
	("capitalized_vat", "cap", "कर (रु)", "Currency", 110),
]
PURCHASE_FIELDS = _BILL_FIELDS + [
	("purchase", None, "जम्मा खरिद मूल्य (रु)", "Currency", 130),
	("tax_free_purchase", None, "कर छुट हुने वस्तुवा सेवाको खरिद / पैठारी मूल्य (रु)", "Currency", 150),
] + _AMOUNT_COLUMNS
RETURN_FIELDS = _BILL_FIELDS + [
	("item_description", None, "खरिद/पैठारी फिर्ता गरिएका वस्तु वा सेवाको विवरण", "Data", 200),
	("qty", None, "खरिद/पैठारी फिर्ता गरिएका वस्तु वा सेवाको परिमाण", "Float", 110),
	("uom", None, "वस्तु वा सेवाको एकाइ", "Data", 90),
	("purchase", None, "जम्मा फिर्ता मूल्य (रु)", "Currency", 130),
	("tax_free_purchase", None, "कर छुट हुने वस्तु वा सेवाको फिर्ता मूल्य (रु)", "Currency", 150),
] + _AMOUNT_COLUMNS
AMOUNT_FIELDS = ["purchase", "tax_free_purchase"] + [field[0] for field in _AMOUNT_COLUMNS]


def _layout(filters):
	"""Title, fields and groups of the book that the filters ask for."""
	if cint(filters.get("is_return")):
		return "खरिद फिर्ता खाता", RETURN_FIELDS, RETURN_GROUPS
	return "खरिद खाता", PURCHASE_FIELDS, PURCHASE_GROUPS


def execute(filters=None):
	filters = frappe._dict(filters or {})
	_title, fields, _groups = _layout(filters)
	columns = register_columns(fields)
	if not (filters.company and filters.from_date and filters.to_date):
		return columns, []
	is_return = cint(filters.is_return)
	data = get_rows(filters, is_return)
	if not data:
		return columns, []
	if is_return:
		# Returns are stored negative; the Return book shows them positive.
		for row in data:
			for field in AMOUNT_FIELDS + ["qty"]:
				row[field] = abs(flt(row.get(field)))
	return columns, data + [total_row("supplier_name", _("Total"), data, AMOUNT_FIELDS)]


def get_rows(filters, is_return):
	conditions = ["pi.docstatus = 1", "pi.is_return = %(is_return)s", "pi.company = %(company)s",
		"pi.posting_date BETWEEN %(from_date)s AND %(to_date)s"]
	params = {"is_return": is_return, "company": filters.company,
		"from_date": filters.from_date, "to_date": filters.to_date}
	suppliers = as_list(filters.supplier)
	if suppliers:
		conditions.append("pi.supplier IN %(suppliers)s")
		params["suppliers"] = tuple(suppliers)

	invoices = frappe.db.sql(
		"""SELECT pi.name, pi.posting_date, pi.bill_no, pi.bill_date, pi.supplier_name,
			pi.base_net_total, pi.base_grand_total, pi.base_rounded_total, pi.disable_rounded_total,
			s.tax_id, s.country
		FROM `tabPurchase Invoice` pi
		JOIN `tabSupplier` s ON s.name = pi.supplier
		WHERE {0}
		ORDER BY pi.posting_date, pi.name""".format(" AND ".join(conditions)),
		params, as_dict=True,
	)
	if not invoices:
		return []
	names = [invoice.name for invoice in invoices]
	vat = vat_by_invoice("Purchase Invoice", names)
	items = _item_summary(names)

	rows = []
	for invoice in invoices:
		net, invoice_vat = flt(invoice.base_net_total, 2), vat.get(invoice.name, 0)
		item = items.get(invoice.name, {})
		row = {
			"pi_name": invoice.name,
			"date": invoice.posting_date,
			# The supplier's bill date is the IRD date; posting date when it is empty.
			"miti": bs(invoice.bill_date or invoice.posting_date),
			"voucher_no": invoice.bill_no or invoice.name,
			"pragyanpatra_no": "",
			"supplier_name": invoice.supplier_name,
			"vat_number": invoice.tax_id or "",
			"purchase": invoice_total(invoice),
			"item_description": item.get("item_description"),
			"qty": item.get("qty"),
			"uom": item.get("uom"),
		}
		row.update(_split_amounts(net, invoice_vat, item.get("fixed_asset_net", 0),
			is_import=(invoice.country or "Nepal") != "Nepal"))
		rows.append(row)
	return rows


def _split_amounts(net, vat, fixed_asset_net, is_import):
	"""Split an invoice's net total and VAT into the book's amount columns."""
	amounts = {field: 0.0 for field in AMOUNT_FIELDS if field != "purchase"}
	if not vat:
		amounts["tax_free_purchase"] = net
		return amounts

	# VAT at 13% of the whole net total means the whole bill is taxable. Otherwise
	# (an "Actual" VAT amount) only VAT / 13% of it is; the rest is tax free.
	if abs(net * VAT_RATE - vat) <= 1:
		taxable = net
	else:
		taxable = min(net, flt(vat / VAT_RATE, 2))
	amounts["tax_free_purchase"] = flt(net - taxable, 2)

	# Fixed-asset items take their share of the taxable value and VAT.
	capital_share = (fixed_asset_net / net) if net else 0
	capital_value, capital_vat = flt(taxable * capital_share, 2), flt(vat * capital_share, 2)
	amounts["capitalized_purchase"], amounts["capitalized_vat"] = capital_value, capital_vat
	if is_import:
		amounts["taxable_import"], amounts["import_vat"] = flt(taxable - capital_value, 2), flt(vat - capital_vat, 2)
	else:
		amounts["taxable_purchase"], amounts["vat"] = flt(taxable - capital_value, 2), flt(vat - capital_vat, 2)
	return amounts


def _item_summary(names):
	"""Item names, qty, UOMs and the net amount of fixed-asset items, per invoice."""
	summary = {}
	for row in frappe.db.sql(
		"""SELECT parent, GROUP_CONCAT(DISTINCT item_name SEPARATOR ', ') AS item_description,
			SUM(qty) AS qty, GROUP_CONCAT(DISTINCT uom SEPARATOR ', ') AS uom,
			SUM(CASE WHEN is_fixed_asset = 1 THEN base_net_amount ELSE 0 END) AS fixed_asset_net
		FROM `tabPurchase Invoice Item` WHERE parent IN %(names)s GROUP BY parent""",
		{"names": tuple(names)}, as_dict=True,
	):
		summary[row.parent] = {"item_description": row.item_description, "qty": flt(row.qty),
			"uom": row.uom, "fixed_asset_net": flt(row.fixed_asset_net)}
	return summary


@frappe.whitelist()
def download_pdf(filters, orientation=None, view=None):
	filters = parse_filters(filters)
	title, fields, groups = _layout(filters)
	_, data = execute(filters)
	register_pdf(title, filters, fields, groups, data, orientation, view, "purchase_register.pdf")


@frappe.whitelist()
def download_excel(filters):
	filters = parse_filters(filters)
	title, fields, groups = _layout(filters)
	_, data = execute(filters)
	register_xlsx(title, filters, fields, groups, data, "purchase_register.xlsx")
