# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Party ledger of Customers/Suppliers, built from every GL Entry of the party (NPR)."""

import math
import os

import frappe
from frappe import _
from frappe.utils import flt

from rpl_live.custom_code.reports.common import (
	PARTY_NAME_FIELD,
	PARTY_TYPES,
	as_list,
	balance_text,
	bs,
	fmt,
	money,
	paginate,
	parse_filters,
	send_pdf,
	vat_by_invoice,
)

# Printed lines per PDF page, and how many characters fit across the full page
# width (a column fits its share of that).
PDF_LINES_PER_PAGE = {"Portrait": 58, "Landscape": 34}
PDF_CHARS_PER_PAGE_WIDTH = {"Portrait": 150, "Landscape": 200}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = get_columns(filters)
	if not (filters.company and filters.from_date and filters.to_date):
		return columns, []
	return columns, get_data(filters)


def get_columns(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"label": _("S.No."), "fieldname": "sr_no", "fieldtype": "Int", "width": 55},
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 95},
		{"label": _("Miti (BS)"), "fieldname": "miti", "fieldtype": "Data", "width": 100},
		{"label": _("Voucher No."), "fieldname": "voucher_no", "fieldtype": "Data", "width": 170},
		# align is fixed: the datatable otherwise guesses it from the first row
		{"label": _("Description"), "fieldname": "description", "fieldtype": "Data", "width": 340, "align": "left"},
	]
	if filters.get("detailed_mapping"):
		# Item code/name sit under Voucher No./Description on the indented detail rows.
		columns += [
			{"label": "", "fieldname": "detail_qty", "fieldtype": "Data", "width": 65},
			{"label": "", "fieldname": "detail_uom", "fieldtype": "Data", "width": 60},
			{"label": "", "fieldname": "detail_rate", "fieldtype": "Currency", "width": 95},
			{"label": "", "fieldname": "detail_amount", "fieldtype": "Currency", "width": 105},
		]
	columns += [
		{"label": _("Debit"), "fieldname": "debit", "fieldtype": "Currency", "width": 120},
		{"label": _("Credit"), "fieldname": "credit", "fieldtype": "Currency", "width": 120},
		{"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "width": 135},
	]
	if filters.get("show_remarks"):
		columns.append({"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 240})
	return columns


def get_data(filters):
	party_types = [value for value in as_list(filters.party_type) if value in PARTY_TYPES] or ["Customer"]
	parties = as_list(filters.party)
	accounts = as_list(filters.account)
	conditions = [
		"gle.company = %(company)s",
		"gle.party_type IN %(party_types)s",
		"gle.is_cancelled = 0",
	]
	params = {"company": filters.company, "party_types": tuple(party_types),
		"from_date": filters.from_date, "to_date": filters.to_date}
	if parties:
		conditions.append("gle.party IN %(parties)s")
		params["parties"] = tuple(parties)
	if accounts:
		conditions.append("gle.account IN %(accounts)s")
		params["accounts"] = tuple(accounts)
	where = " AND ".join(conditions)

	# Opening = before From Date, or marked Is Opening (same rule as the RPL letters).
	opening = frappe.db.sql(
		"""SELECT gle.party_type, gle.party, COALESCE(SUM(gle.debit), 0) debit, COALESCE(SUM(gle.credit), 0) credit
		FROM `tabGL Entry` gle WHERE {where}
		AND (gle.posting_date < %(from_date)s OR gle.is_opening = 'Yes')
		GROUP BY gle.party_type, gle.party""".format(where=where),
		params, as_dict=True,
	)
	entries = frappe.db.sql(
		"""SELECT gle.name, gle.party_type, gle.party, gle.posting_date, gle.voucher_type, gle.voucher_no,
		gle.account, gle.against, gle.debit, gle.credit, gle.remarks, gle.creation
		FROM `tabGL Entry` gle WHERE {where}
		AND gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
		AND IFNULL(gle.is_opening, 'No') != 'Yes'
		ORDER BY gle.party, gle.posting_date, gle.creation, gle.name""".format(where=where),
		params, as_dict=True,
	)
	entries = _merge_gl_entries(entries, detailed=bool(filters.get("detailed_mapping")))
	party_ids = {(row.party_type, row.party) for row in opening + entries}
	labels = _party_labels(party_ids)
	openings = {(row.party_type, row.party): (flt(row.debit), flt(row.credit)) for row in opening}
	by_party = {}
	for entry in entries:
		by_party.setdefault((entry.party_type, entry.party), []).append(entry)
	remarks = _fetch_remarks(entries) if filters.get("show_remarks") else {}
	details = _fetch_details(entries) if filters.get("detailed_mapping") else {}

	if filters.get("merge_party"):
		# All selected parties as one statement, in date order.
		entries = sorted(entries, key=lambda row: (row.posting_date, row.creation, row.name))
		opening_label = "Opening Balance"
		if parties:
			name_of = {party: label for (_party_type, party), label in labels.items()}
			opening_label = "Opening Balance: " + ", ".join(name_of.get(party, party) for party in parties)
		return _rows_for_section(
			"All Selected Parties", entries,
			sum(value[0] for value in openings.values()),
			sum(value[1] for value in openings.values()),
			filters, remarks, details, show_party_header=False, opening_label=opening_label,
		)

	rows = []
	for party in sorted(party_ids, key=lambda value: (labels.get(value) or value[1]).lower()):
		opening_debit, opening_credit = openings.get(party, (0, 0))
		# With no party picked, skip parties with a zero opening and no entries in the period.
		if not parties and not by_party.get(party) and abs(opening_debit - opening_credit) < 0.005:
			continue
		rows.extend(_rows_for_section(
			labels.get(party, party[1]), by_party.get(party, []), opening_debit, opening_credit,
			filters, remarks, details, show_party_header=True,
		))

	# Unless exactly one party is picked, add totals across all parties.
	if len(parties) != 1:
		rows = _with_grand_totals(rows)
	return rows


def _with_grand_totals(rows):
	"""Wrap the party sections with Total Opening / Total Period Closing / Total Closing rows."""
	totals = {kind: [0.0, 0.0, 0.0] for kind in ("opening", "period", "closing")}
	for row in rows:
		if row.get("kind") in totals:
			total = totals[row["kind"]]
			total[0] += flt(row.get("debit"))
			total[1] += flt(row.get("credit"))
			total[2] += flt(row.get("balance"))

	def total_row(label, kind, **extra):
		debit, credit, balance = (flt(value, 2) for value in totals[kind])
		return dict({"description": label, "debit": debit or None, "credit": credit or None,
			"balance": balance, "is_summary": 1, "bold": 1}, **extra)

	return (
		[total_row("Total Opening Balance", "opening")]
		+ rows
		+ [total_row("Total Period Closing", "period"), total_row("Total Closing Balance", "closing", is_closing=1)]
	)


def _rows_for_section(party_label, entries, opening_debit, opening_credit, filters, remarks, details,
		show_party_header, opening_label="Opening Balance"):
	rows = []
	if show_party_header:
		rows.append({"description": party_label, "is_party_header": 1})
	# "kind" tags the three summary rows so _with_grand_totals can add them up.
	rows.append({"description": opening_label, "debit": opening_debit or None, "credit": opening_credit or None,
		"balance": opening_debit - opening_credit, "is_summary": 1, "bold": 1, "kind": "opening"})
	running = opening_debit - opening_credit
	period_debit = period_credit = 0
	# A voucher can have more than one GL leg in Detailed Mapping; its items show once.
	detail_vouchers_shown = set()
	for number, entry in enumerate(entries, 1):
		debit, credit = flt(entry.debit), flt(entry.credit)
		running += debit - credit
		period_debit += debit
		period_credit += credit
		rows.append({
			"sr_no": number, "posting_date": entry.posting_date, "miti": bs(entry.posting_date),
			"voucher_type": entry.voucher_type, "voucher_no": entry.voucher_no,
			"description": entry.against or entry.voucher_type,
			"debit": debit or None, "credit": credit or None, "balance": running,
			"remarks": remarks.get((entry.voucher_type, entry.voucher_no), entry.remarks or ""),
		})
		voucher_key = (entry.voucher_type, entry.voucher_no)
		if filters.get("detailed_mapping") and voucher_key not in detail_vouchers_shown:
			rows.extend(details.get(voucher_key, []))
			detail_vouchers_shown.add(voucher_key)
	rows.append({"description": "For the Periods", "debit": period_debit or None, "credit": period_credit or None,
		"balance": period_debit - period_credit, "is_summary": 1, "bold": 1, "kind": "period"})
	rows.append({"description": "Closing Balance", "debit": (opening_debit + period_debit) or None,
		"credit": (opening_credit + period_credit) or None, "balance": running,
		"is_summary": 1, "bold": 1, "is_closing": 1, "kind": "closing"})
	return rows


def _party_labels(party_ids):
	labels = {}
	for party_type in PARTY_TYPES:
		names = [name for selected_type, name in party_ids if selected_type == party_type]
		if not names:
			continue
		field = PARTY_NAME_FIELD[party_type]
		for row in frappe.get_all(party_type, filters={"name": ("in", names)}, fields=["name", field]):
			labels[(party_type, row.name)] = row.get(field) or row.name
	return labels


def _merge_gl_entries(entries, detailed=False):
	"""One ledger line per voucher (compact), or one per voucher + against (detailed).

	Journal Entries keep one line per account when the party is on more than one
	account. A Payment Entry shows its net amount once.
	"""
	grouped, order = {}, []
	je_accounts = {}
	if not detailed:
		for entry in entries:
			if entry.voucher_type == "Journal Entry":
				je_accounts.setdefault((entry.party_type, entry.party, entry.posting_date, entry.voucher_no), set()).add(entry.account)

	for entry in entries:
		if detailed:
			key = (entry.party_type, entry.party, entry.posting_date, entry.voucher_type, entry.voucher_no, entry.against or "")
		elif entry.voucher_type == "Journal Entry":
			key = (entry.party_type, entry.party, entry.posting_date, entry.voucher_type, entry.voucher_no, entry.account)
		elif entry.voucher_type == "Payment Entry":
			key = (entry.party_type, entry.party, entry.voucher_type, entry.voucher_no)
		else:
			key = (entry.party_type, entry.party, entry.posting_date, entry.voucher_type, entry.voucher_no)
		if key not in grouped:
			grouped[key] = frappe._dict({
				"name": entry.name, "party_type": entry.party_type, "party": entry.party,
				"posting_date": entry.posting_date, "voucher_type": entry.voucher_type, "voucher_no": entry.voucher_no,
				"account": entry.account, "remarks": entry.remarks, "creation": entry.creation,
				"debit": 0.0, "credit": 0.0, "descriptions": [],
			})
			order.append(key)
		row = grouped[key]
		row.debit += flt(entry.debit)
		row.credit += flt(entry.credit)
		row.descriptions.append((entry.against or "").strip())

	merged = []
	for key in order:
		row = grouped[key]
		if row.voucher_type == "Payment Entry":
			net = row.debit - row.credit
			row.debit, row.credit = (net, 0.0) if net >= 0 else (0.0, -net)
		row.debit, row.credit = flt(row.debit, 2), flt(row.credit, 2)
		descriptions = list(dict.fromkeys(item for item in row.descriptions if item))
		longest = max(descriptions, key=len) if descriptions else row.voucher_type
		if row.voucher_type == "Journal Entry" and len(je_accounts.get((row.party_type, row.party, row.posting_date, row.voucher_no), ())) > 1:
			row.against = row.account or longest
		else:
			row.against = longest
		del row["descriptions"]
		merged.append(row)
	return merged


def _voucher_names(entries, voucher_type):
	return list({entry.voucher_no for entry in entries if entry.voucher_type == voucher_type and entry.voucher_no})


def _fetch_remarks(entries):
	"""Voucher remarks; a Purchase Invoice's own Remark field comes first when filled."""
	remarks = {}
	sources = (
		("Sales Invoice", ["remarks"]),
		("Purchase Invoice", ["custom_remark", "remarks"]),
		("Payment Entry", ["remarks"]),
		("Journal Entry", ["user_remark"]),
	)
	for doctype, fieldnames in sources:
		fieldnames = [field for field in fieldnames if frappe.db.has_column(doctype, field)]
		names = _voucher_names(entries, doctype)
		if not names or not fieldnames:
			continue
		for row in frappe.get_all(doctype, filters={"name": ("in", names)}, fields=["name"] + fieldnames):
			remarks[(doctype, row.name)] = next((row.get(field) for field in fieldnames if row.get(field)), "")
	return remarks


def _fetch_details(entries):
	"""Item rows + VAT row under invoices, and invoice references under payments, in NPR."""
	details = {}
	for voucher_type in ("Sales Invoice", "Purchase Invoice"):
		names = _voucher_names(entries, voucher_type)
		if not names:
			continue
		items = frappe.get_all(
			"{0} Item".format(voucher_type), filters={"parent": ("in", names)},
			fields=["parent", "item_code", "item_name", "qty", "uom", "base_rate", "base_amount"], order_by="parent, idx",
		)
		for item in items:
			details.setdefault((voucher_type, item.parent), []).append({
				"voucher_no": item.item_code or "", "description": item.item_name or item.item_code or "",
				"detail_qty": flt(item.qty), "detail_uom": item.uom or "",
				"detail_rate": item.base_rate, "detail_amount": item.base_amount, "is_detail": 1,
			})
		vat = vat_by_invoice(voucher_type, names)
		for name in names:
			details.setdefault((voucher_type, name), []).append({
				"voucher_no": "ADD :", "description": "VAT", "detail_amount": vat.get(name, 0), "is_detail": 1,
			})

	names = _voucher_names(entries, "Payment Entry")
	if names:
		# Allocated amounts are in the party's currency; the exchange rate of the
		# party's side of the payment turns them into NPR.
		payments = {
			row.name: row for row in frappe.get_all(
				"Payment Entry", filters={"name": ("in", names)},
				fields=["name", "payment_type", "source_exchange_rate", "target_exchange_rate", "unallocated_amount"],
			)
		}

		def to_npr(payment, amount):
			rate = payment.source_exchange_rate if payment.payment_type == "Receive" else payment.target_exchange_rate
			return flt(flt(amount) * (flt(rate) or 1), 2)

		references = frappe.get_all(
			"Payment Entry Reference", filters={"parent": ("in", names)},
			fields=["parent", "reference_doctype", "reference_name", "allocated_amount"], order_by="parent, idx",
		)
		for reference in references:
			details.setdefault(("Payment Entry", reference.parent), []).append({
				"voucher_no": reference.reference_name or "", "description": reference.reference_doctype or "",
				"detail_amount": to_npr(payments[reference.parent], reference.allocated_amount), "is_detail": 1,
			})
		for payment in payments.values():
			if flt(payment.unallocated_amount):
				details.setdefault(("Payment Entry", payment.name), []).append({
					"voucher_no": "Advance", "description": "",
					"detail_amount": to_npr(payment, payment.unallocated_amount), "is_detail": 1,
				})
	return details


@frappe.whitelist()
def get_parties(party_type, txt=None):
	"""Party options of the picked party types. A name that is both a Customer and a
	Supplier is one option, since the report filters by name and party type anyway."""
	party_types = [value for value in as_list(party_type) if value in PARTY_TYPES] or ["Customer"]
	by_name = {}
	for selected_type in party_types:
		label = PARTY_NAME_FIELD[selected_type]
		rows = frappe.db.sql(
			"""SELECT name AS value, `{0}` AS label FROM `tab{1}`
			WHERE name LIKE %(txt)s OR `{0}` LIKE %(txt)s ORDER BY `{0}` LIMIT 50""".format(label, selected_type),
			{"txt": "%{0}%".format((txt or "").strip())}, as_dict=True,
		)
		for row in rows:
			option = by_name.setdefault(row.value, {"value": row.value, "label": row.label or row.value, "types": []})
			option["types"].append(selected_type)
	options = sorted(by_name.values(), key=lambda option: (option["label"] or "").lower())[:50]
	for option in options:
		option["description"] = "{0}: {1}".format(", ".join(option.pop("types")), option["value"])
	return options


# ── PDF ──────────────────────────────────────────────────────────────────────

def _pdf_widths(detailed, show_remarks):
	"""Column widths in % of the page. Description takes what the others leave."""
	widths = {"date": 8, "miti": 8, "voucher": 13, "debit": 10, "credit": 10, "balance": 11}
	if detailed:
		widths.update({"date": 7, "miti": 7, "voucher": 12, "debit": 9, "credit": 9, "balance": 10,
			"qty": 4, "uom": 4, "rate": 6, "amount": 7})
	if show_remarks:
		widths["remarks"] = 14 if detailed else 18
	widths["description"] = 100 - sum(widths.values())
	return widths


def _lines(text, width_percent, orientation):
	"""Printed lines a text takes in a column of the given width."""
	chars = max(6, int(PDF_CHARS_PER_PAGE_WIDTH[orientation] * width_percent / 100))
	return max(1, math.ceil(len(text or "") / chars))


def _row_lines(row, widths, orientation):
	"""Printed lines of a row: the tallest of its wrapping columns."""
	if row.get("is_party_header"):
		return 1
	lines = max(_lines(row.get("voucher_no"), widths["voucher"], orientation),
		_lines(row.get("description"), widths["description"], orientation))
	if "remarks" in widths and not row.get("is_detail"):
		lines = max(lines, _lines(row.get("remarks"), widths["remarks"], orientation))
	return lines


@frappe.whitelist()
def download_pdf(filters, orientation=None, view=None):
	"""Same PDF for the Download PDF button and for Print (view=1 opens it in the tab)."""
	filters = parse_filters(filters)
	orientation = orientation if orientation in ("Portrait", "Landscape") else "Landscape"
	_, data = execute(filters)
	widths = _pdf_widths(bool(filters.get("detailed_mapping")), bool(filters.get("show_remarks")))
	pages = paginate(
		data, PDF_LINES_PER_PAGE[orientation],
		row_lines=lambda row: _row_lines(row, widths, orientation),
		# A party name never ends a page; it moves down with its Opening Balance.
		keep_with_next=lambda row: row.get("is_party_header"),
	)
	party_types = [value for value in as_list(filters.party_type) if value in PARTY_TYPES] or ["Customer"]
	with open(os.path.join(os.path.dirname(__file__), "party_ledger_pdf.html")) as template_file:
		html = frappe.render_template(template_file.read(), {
			"filters": filters,
			"party_types": ", ".join(party_types),
			"pages": pages,
			"orientation": orientation,
			"widths": widths,
			"fmt": fmt,
			"money": money,
			"balance": balance_text,
		})
	send_pdf(html, "party_ledger.pdf", orientation, view)
