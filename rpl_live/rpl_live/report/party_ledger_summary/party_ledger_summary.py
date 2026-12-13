# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""One row per Customer/Supplier: opening, debit, credit and closing balance (NPR).

Amounts come straight from GL Entry with the same opening rule as the RPL
balance confirmation letters and Party Ledger (before From Date, or marked
Is Opening), so a party's closing here equals its Party Ledger closing.
"""

import math
import os

import frappe
from frappe import _
from frappe.utils import cint, flt

from rpl_live.custom_code.reports.common import (
	PARTY_NAME_FIELD,
	PARTY_TYPES,
	as_list,
	balance_text,
	money,
	paginate,
	parse_filters,
	send_pdf,
)

GROUP_FIELD = {"Customer": "customer_group", "Supplier": "supplier_group"}
GROUP_DOCTYPE = {"Customer": "Customer Group", "Supplier": "Supplier Group"}
GROUP_NAME_FIELD = {"Customer": "customer_group_name", "Supplier": "supplier_group_name"}

# Printed lines per PDF page, and how many characters of the Code / Name
# columns fit on one printed line (longer text wraps to more lines).
PDF_LINES_PER_PAGE = {"Portrait": 60, "Landscape": 28}
PDF_CODE_CHARS_PER_LINE = {"Portrait": 32, "Landscape": 40}
PDF_NAME_CHARS_PER_LINE = {"Portrait": 40, "Landscape": 50}


def _party_type(filters):
	return filters.get("party_type") if filters.get("party_type") in PARTY_TYPES else "Customer"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = get_columns(filters)
	if not (filters.company and filters.from_date and filters.to_date):
		return columns, []
	return columns, get_data(filters)


def get_columns(filters=None):
	filters = frappe._dict(filters or {})
	is_customer = _party_type(filters) == "Customer"
	return [
		# Data, not Link, so the inline column filter can search it. The JS
		# formatter turns it into a link to the Customer/Supplier.
		{"label": _("Customer Code") if is_customer else _("Vendor Code"), "fieldname": "party", "fieldtype": "Data", "width": 160},
		{"label": _("Customer Name") if is_customer else _("Vendor Name"), "fieldname": "party_name", "fieldtype": "Data", "width": 260, "align": "left"},
		{"label": _("VAT/PAN"), "fieldname": "tax_id", "fieldtype": "Data", "width": 120},
		{"label": _("Opening"), "fieldname": "opening", "fieldtype": "Currency", "width": 150},
		{"label": _("Debit"), "fieldname": "debit", "fieldtype": "Currency", "width": 140},
		{"label": _("Credit"), "fieldname": "credit", "fieldtype": "Currency", "width": 140},
		{"label": _("Closing"), "fieldname": "closing", "fieldtype": "Currency", "width": 160},
	]


def get_data(filters):
	party_type = _party_type(filters)
	parties = as_list(filters.party)
	party_groups = as_list(filters.party_group)
	accounts = as_list(filters.account)

	conditions = [
		"gle.is_cancelled = 0",
		"gle.company = %(company)s",
		"gle.party_type = %(party_type)s",
		"IFNULL(gle.party, '') != ''",
	]
	params = {"company": filters.company, "party_type": party_type,
		"from_date": filters.from_date, "to_date": filters.to_date}

	# Party and Party Group filters both narrow the list of parties.
	if parties or party_groups:
		master_filters = {}
		if parties:
			master_filters["name"] = ("in", parties)
		if party_groups:
			master_filters[GROUP_FIELD[party_type]] = ("in", party_groups)
		allowed = frappe.get_all(party_type, filters=master_filters, pluck="name")
		if not allowed:
			return []
		conditions.append("gle.party IN %(allowed)s")
		params["allowed"] = tuple(allowed)
	if accounts:
		conditions.append("gle.account IN %(accounts)s")
		params["accounts"] = tuple(accounts)

	# Is Opening rows are kept out of the period debit/credit so they count once.
	totals = frappe.db.sql(
		"""
		SELECT gle.party,
			COALESCE(SUM(CASE WHEN gle.posting_date < %(from_date)s OR gle.is_opening = 'Yes'
				THEN gle.debit - gle.credit END), 0) AS opening,
			COALESCE(SUM(CASE WHEN gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
				AND IFNULL(gle.is_opening, 'No') != 'Yes' THEN gle.debit END), 0) AS debit,
			COALESCE(SUM(CASE WHEN gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
				AND IFNULL(gle.is_opening, 'No') != 'Yes' THEN gle.credit END), 0) AS credit
		FROM `tabGL Entry` gle
		WHERE {conditions}
		GROUP BY gle.party
		""".format(conditions=" AND ".join(conditions)),
		params, as_dict=True,
	)
	if not totals:
		return []

	info = _party_info(party_type, [row.party for row in totals])
	show_zero = cint(filters.show_zero_balance)
	closing_drcr = (filters.closing_drcr or "").strip()

	records = []
	for row in totals:
		opening, debit, credit = flt(row.opening, 2), flt(row.debit, 2), flt(row.credit, 2)
		closing = flt(opening + debit - credit, 2)
		if not show_zero and closing == 0:
			continue
		# Closing DB/CR: DB keeps debit closings (> 0), CR keeps credit closings (< 0).
		if closing_drcr == "DB" and closing <= 0:
			continue
		if closing_drcr == "CR" and closing >= 0:
			continue
		party = info.get(row.party, {})
		records.append({
			"party": row.party,
			"party_name": party.get("party_name") or row.party,
			"tax_id": party.get("tax_id") or "",
			"party_group": party.get("party_group") or _("Ungrouped"),
			"opening": opening,
			"debit": debit,
			"credit": credit,
			"closing": closing,
		})
	if not records:
		return []

	if filters.report_type == "Group Wise":
		return _group_wise(records)
	return _super_summary(records, party_type)


def _party_info(party_type, names):
	"""Name, VAT/PAN and readable group name of each party, keyed by party id."""
	rows = frappe.get_all(
		party_type,
		filters={"name": ("in", names)},
		fields=["name", "{0} as party_name".format(PARTY_NAME_FIELD[party_type]),
			"{0} as party_group".format(GROUP_FIELD[party_type]), "tax_id"],
	)
	group_ids = list({row.party_group for row in rows if row.party_group})
	group_names = {}
	if group_ids:
		name_field = GROUP_NAME_FIELD[party_type]
		for group in frappe.get_all(GROUP_DOCTYPE[party_type], filters={"name": ("in", group_ids)}, fields=["name", name_field]):
			group_names[group.name] = group.get(name_field) or group.name

	info = {}
	for row in rows:
		row.party_group = group_names.get(row.party_group) or row.party_group
		info[row.name] = row
	return info


def _super_summary(records, party_type):
	"""Flat list of parties, then one grand total row."""
	records.sort(key=lambda row: row["party"] or "")
	noun = "Customers" if party_type == "Customer" else "Vendors"
	total = {
		"party": "",
		"party_name": "Closing Totals ({0} {1})".format(len(records), noun),
		"is_grand_total": 1,
		"bold": 1,
	}
	for field in ("opening", "debit", "credit", "closing"):
		total[field] = flt(sum(row[field] for row in records), 2)
	return records + [total]


def _group_wise(records):
	"""Group header, its parties, then 'Group Total for : X'. No grand total."""
	records.sort(key=lambda row: ((row["party_group"] or "").lower(), row["party"] or ""))
	data = []
	group_total = None

	def add_group_total():
		row = {"party": "", "party_name": "Group Total for : {0}".format(group_total["group"]),
			"is_group_total": 1, "bold": 1}
		for field in ("opening", "debit", "credit", "closing"):
			row[field] = flt(group_total[field], 2)
		data.append(row)

	for record in records:
		if group_total is None or record["party_group"] != group_total["group"]:
			if group_total:
				add_group_total()
			group_total = {"group": record["party_group"], "opening": 0, "debit": 0, "credit": 0, "closing": 0}
			data.append({"party": record["party_group"], "party_name": "", "is_group_header": 1, "bold": 1})
		data.append(record)
		for field in ("opening", "debit", "credit", "closing"):
			group_total[field] += record[field]
	add_group_total()
	return data


# ── Filter dropdowns ─────────────────────────────────────────────────────────

@frappe.whitelist()
def get_parties(party_type, txt=None):
	party_type = party_type if party_type in PARTY_TYPES else "Customer"
	name_field = PARTY_NAME_FIELD[party_type]
	return frappe.db.sql(
		"""SELECT name AS value, `{0}` AS label, name AS description
		FROM `tab{1}` WHERE name LIKE %(txt)s OR `{0}` LIKE %(txt)s
		ORDER BY `{0}` LIMIT 50""".format(name_field, party_type),
		{"txt": "%{0}%".format((txt or "").strip())}, as_dict=True,
	)


@frappe.whitelist()
def get_party_groups(party_type, txt=None):
	party_type = party_type if party_type in PARTY_TYPES else "Customer"
	name_field = GROUP_NAME_FIELD[party_type]
	return frappe.db.sql(
		"""SELECT name AS value, `{0}` AS label, name AS description
		FROM `tab{1}` WHERE name LIKE %(txt)s OR `{0}` LIKE %(txt)s
		ORDER BY `{0}` LIMIT 50""".format(name_field, GROUP_DOCTYPE[party_type]),
		{"txt": "%{0}%".format((txt or "").strip())}, as_dict=True,
	)


@frappe.whitelist()
def get_report_accounts(company, party_type=None, txt=None):
	"""Only accounts that have GL entries for this company and party type."""
	if not company:
		return []
	party_type = party_type if party_type in PARTY_TYPES else "Customer"
	return frappe.db.sql(
		"""SELECT DISTINCT gle.account AS value, gle.account AS description
		FROM `tabGL Entry` gle
		WHERE gle.is_cancelled = 0 AND gle.company = %(company)s
		AND gle.party_type = %(party_type)s AND gle.account LIKE %(txt)s
		ORDER BY gle.account LIMIT 50""",
		{"company": company, "party_type": party_type, "txt": "%{0}%".format((txt or "").strip())},
		as_dict=True,
	)


# ── Excel and PDF ────────────────────────────────────────────────────────────

def _drcr(value):
	"""Dr/Cr of a signed balance (positive = Dr). Blank for zero."""
	value = flt(value, 2)
	if not value:
		return ""
	return "Dr" if value > 0 else "Cr"


@frappe.whitelist()
def export_xlsx(filters):
	"""Excel with Opening and Closing as plain amounts, each followed by a Dr/Cr column."""
	from frappe.utils.xlsxutils import make_xlsx

	columns, data = execute(parse_filters(filters))
	rows = [[col["label"] for col in columns[:3]] + ["Opening", "Opening Dr/Cr", "Debit", "Credit", "Closing", "Closing Dr/Cr"]]
	for row in data:
		if row.get("is_group_header"):
			rows.append([row.get("party") or "", "", "", "", "", "", "", "", ""])
			continue
		rows.append([
			row.get("party") or "", row.get("party_name") or "", row.get("tax_id") or "",
			abs(flt(row.get("opening"), 2)), _drcr(row.get("opening")),
			flt(row.get("debit")), flt(row.get("credit")),
			abs(flt(row.get("closing"), 2)), _drcr(row.get("closing")),
		])
	xlsx = make_xlsx(rows, "Party Ledger Summary")
	frappe.response.filename = "party_ledger_summary.xlsx"
	frappe.response.filecontent = xlsx.getvalue()
	frappe.response.type = "binary"


def _row_lines(row, orientation):
	"""How many printed lines a row takes: long codes or names wrap."""
	if row.get("is_group_header") or row.get("is_group_total") or row.get("is_grand_total"):
		return 1
	code_lines = math.ceil(len(row.get("party") or "") / PDF_CODE_CHARS_PER_LINE[orientation])
	name_lines = math.ceil(len(row.get("party_name") or "") / PDF_NAME_CHARS_PER_LINE[orientation])
	return max(1, code_lines, name_lines)


@frappe.whitelist()
def download_pdf(filters, orientation=None, view=None):
	"""Same PDF for the Download PDF button and for Print (view=1 opens it in the tab)."""
	filters = parse_filters(filters)
	orientation = orientation if orientation in ("Portrait", "Landscape") else "Portrait"
	_, data = execute(filters)
	pages = paginate(
		data, PDF_LINES_PER_PAGE[orientation],
		row_lines=lambda row: _row_lines(row, orientation),
		keep_with_next=lambda row: row.get("is_group_header"),
	)
	with open(os.path.join(os.path.dirname(__file__), "party_ledger_summary_pdf.html")) as template_file:
		html = frappe.render_template(template_file.read(), {
			"filters": filters,
			"party_type": _party_type(filters),
			"pages": pages,
			"orientation": orientation,
			"report_title": "Party Ledger - {0} - {1}".format(_party_type(filters), filters.report_type or "Super Summary"),
			"money": money,
			"balance": balance_text,
		})
	send_pdf(html, "party_ledger_summary.pdf", orientation, view)
