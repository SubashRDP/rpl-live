# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Small helpers shared by the rpl_live script reports (ledgers and VAT registers)."""

import json
import math

import frappe
from frappe.utils import cint, flt

from rpl_live.custom_code.document_generator.pdf import build_pdf
from rpl_live.custom_code.document_generator.providers import _fmt_inr, bs

PARTY_TYPES = ("Customer", "Supplier")
PARTY_NAME_FIELD = {"Customer": "customer_name", "Supplier": "supplier_name"}


def as_list(value):
	"""Turn a MultiSelectList value (list or JSON string) into a clean list."""
	if not value:
		return []
	if isinstance(value, str):
		value = value.strip()
		if value.startswith("["):
			try:
				value = json.loads(value)
			except ValueError:
				pass
	if isinstance(value, (list, tuple, set)):
		return [item for item in value if item]
	return [value]


def parse_filters(filters):
	"""Filters arrive as a JSON string from window.open() URLs."""
	return frappe._dict(json.loads(filters) if isinstance(filters, str) else (filters or {}))


def fmt(value):
	"""Indian-style amount (1,50,000.00); blank for zero, like the RPL letters."""
	return _fmt_inr(value)


def money(value):
	"""Indian-style amount; 0.00 for zero."""
	return _fmt_inr(value) or "0.00"


def balance_text(value):
	"""Balance as amount + DB/CR (positive = DB)."""
	value = flt(value, 2)
	return "{0} {1}".format(money(abs(value)), "DB" if value >= 0 else "CR")


def paginate(rows, lines_per_page, row_lines=None, keep_with_next=None):
	"""Split rows into PDF pages by printed lines.

	row_lines(row) gives how many lines a row takes (default 1).
	keep_with_next(row) is True for a row that must not end a page (e.g. a header).
	"""
	pages, current, used = [], [], 0
	for row in rows:
		lines = row_lines(row) if row_lines else 1
		if current and used + lines > lines_per_page:
			carry = []
			while keep_with_next and len(current) > 1 and keep_with_next(current[-1]):
				carry.insert(0, current.pop())
			pages.append(current)
			current = carry
			used = sum(row_lines(r) if row_lines else 1 for r in carry)
		current.append(row)
		used += lines
	if current:
		pages.append(current)
	return pages or [[]]


def send_pdf(html, filename, orientation="Portrait", view=None, margins=None):
	"""Send the PDF to the browser: in the tab for Print (view=1), else as a download.

	Page numbers are printed inside the page body by the templates, because the
	wkhtmltopdf text footer only works on the patched-Qt build.
	"""
	pdf = build_pdf(html, orientation=orientation, footer=False, margins=margins or {
		"margin-top": "10mm", "margin-right": "8mm", "margin-bottom": "10mm", "margin-left": "8mm",
	})
	frappe.response.filename = filename
	frappe.response.filecontent = pdf
	frappe.response.type = "pdf" if cint(view) else "download"


def vat_by_invoice(invoice_doctype, names):
	"""VAT in NPR per invoice, from the tax rows whose account has "VAT" in its name.

	Uses the amount after discount: with a discount on Grand Total this is the
	amount that is posted to the GL (base_tax_amount is the amount before it).
	Deducted rows on a Purchase Invoice count as negative.
	"""
	if not names:
		return {}
	tax_doctype = "Sales Taxes and Charges" if invoice_doctype == "Sales Invoice" else "Purchase Taxes and Charges"
	sign = "1"
	if tax_doctype == "Purchase Taxes and Charges":
		sign = "CASE WHEN t.add_deduct_tax = 'Deduct' THEN -1 ELSE 1 END"
	rows = frappe.db.sql(
		"""SELECT t.parent, SUM({sign} * t.base_tax_amount_after_discount_amount) AS vat
		FROM `tab{tax_doctype}` t
		WHERE t.parenttype = %(doctype)s AND t.parent IN %(names)s AND t.account_head LIKE %(vat)s
		GROUP BY t.parent""".format(sign=sign, tax_doctype=tax_doctype),
		{"doctype": invoice_doctype, "names": tuple(names), "vat": "%VAT%"},
		as_dict=True,
	)
	return {row.parent: flt(row.vat, 2) for row in rows}


# ── IRD VAT register (Sales / Purchase book) helpers ─────────────────────────

def vat_heading(company, to_date):
	"""PAN, company name, BS year and BS month name (tax period) for the register heading."""
	heading = {"pan": "", "company_name": company or "", "bs_year": "", "tax_period": ""}
	if company:
		heading["pan"] = frappe.db.get_value("Company", company, "tax_id") or ""
	if to_date:
		try:
			import nepali_datetime

			bs_date = nepali_datetime.date.from_datetime_date(frappe.utils.getdate(to_date))
			heading["bs_year"] = str(bs_date.year)
			heading["tax_period"] = bs_date.strftime("%B")
		except Exception:
			pass
	return heading


def register_layout(fields, groups):
	"""Header layout of an IRD book.

	fields: (fieldname, group or None, label, fieldtype, width) in column order.
	Returns body_fields (one per column) and row1: a group cell spans its
	columns; a column without a group spans both header rows.
	"""
	body_fields = [
		{"key": fieldname, "group": group, "label": label,
			"align": "r" if fieldtype in ("Currency", "Float") else "l",
			"is_amount": fieldtype == "Currency"}
		for fieldname, group, label, fieldtype, width in fields
	]
	row1, index = [], 0
	while index < len(body_fields):
		field = body_fields[index]
		if field["group"]:
			end = index
			while end < len(body_fields) and body_fields[end]["group"] == field["group"]:
				end += 1
			row1.append({"text": groups[field["group"]], "colspan": end - index, "rowspan": 1})
			index = end
		else:
			row1.append({"text": field["label"], "colspan": 1, "rowspan": 2})
			index += 1
	return {"row1": row1, "body_fields": body_fields}


def register_columns(fields):
	return [{"fieldname": f, "label": label, "fieldtype": ftype, "width": width}
		for f, _group, label, ftype, width in fields]


def register_pdf(title, filters, fields, groups, data, orientation, view, filename):
	"""PDF of an IRD book with the shared template; page numbers in the page body."""
	orientation = orientation if orientation in ("Portrait", "Landscape") else "Landscape"
	text_fields = [field[0] for field in fields if field[3] == "Data"]

	def row_lines(row):
		# A text cell wraps after about 20 characters (bill no, names, items).
		return max([1] + [math.ceil(len(str(row.get(field) or "")) / 20) for field in text_fields])

	pages = paginate(data, 34 if orientation == "Landscape" else 50, row_lines=row_lines)
	html = frappe.render_template("rpl_live/templates/reports/vat_register_pdf.html", {
		"title": title,
		"filters": filters,
		"heading": vat_heading(filters.company, filters.to_date),
		"layout": register_layout(fields, groups),
		"pages": pages,
		"orientation": orientation,
		"fmt": fmt,
	})
	send_pdf(html, filename, orientation, view)


def register_xlsx(title, filters, fields, groups, data, filename):
	"""Excel of an IRD book: title, PAN line, merged group headers, then the rows."""
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Border, Font, Side
	from openpyxl.utils import get_column_letter

	layout = register_layout(fields, groups)
	body_fields = layout["body_fields"]
	heading = vat_heading(filters.company, filters.to_date)
	column_count = len(body_fields)

	workbook = Workbook()
	sheet = workbook.active
	sheet.title = title[:31]
	thin = Side(style="thin", color="999999")
	border = Border(left=thin, right=thin, top=thin, bottom=thin)
	center = Alignment(horizontal="center", vertical="center", wrap_text=True)
	left = Alignment(horizontal="left", vertical="center", wrap_text=True)
	right = Alignment(horizontal="right", vertical="center")

	def merged_line(row, text, bold=False, size=None, align=center):
		cell = sheet.cell(row=row, column=1, value=text)
		cell.font = Font(bold=bold, size=size)
		cell.alignment = align
		sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=column_count)

	merged_line(1, title, bold=True, size=16)
	merged_line(2, "(नियम २३ को उपनियम (१) को खण्ड  (ज) संग सम्बन्धित )")
	merged_line(4, "करदाता दर्ता नं (PAN) : {pan}      करदाताको नाम: {company_name}      साल: {bs_year}      कर अवधि: {tax_period}".format(**heading),
		bold=True, align=left)

	# Header rows 5 and 6: a group spans its columns in row 5, its labels go in row 6;
	# a column without a group is merged across both rows.
	column = 1
	for cell_info in layout["row1"]:
		cell = sheet.cell(row=5, column=column, value=cell_info["text"])
		cell.font, cell.alignment, cell.border = Font(bold=True), center, border
		if cell_info["rowspan"] == 2:
			sheet.merge_cells(start_row=5, start_column=column, end_row=6, end_column=column)
		else:
			sheet.merge_cells(start_row=5, start_column=column, end_row=5, end_column=column + cell_info["colspan"] - 1)
			for offset in range(cell_info["colspan"]):
				sub = sheet.cell(row=6, column=column + offset, value=body_fields[column - 1 + offset]["label"])
				sub.font, sub.alignment, sub.border = Font(bold=True), center, border
		column += cell_info["colspan"]

	for row_number, row in enumerate(data, start=7):
		for column_number, field in enumerate(body_fields, start=1):
			cell = sheet.cell(row=row_number, column=column_number, value=row.get(field["key"]))
			cell.border = border
			cell.alignment = right if field["align"] == "r" else left
			if field["is_amount"]:
				cell.number_format = "#,##0.00"
			if row.get("bold"):
				cell.font = Font(bold=True)

	# Width: at least 18, wider for long values, at most 45.
	for column_number, field in enumerate(body_fields, start=1):
		longest = max([len(row.get(field["key"])) for row in data if isinstance(row.get(field["key"]), str)] or [0])
		sheet.column_dimensions[get_column_letter(column_number)].width = min(max(18, longest + 2), 45)

	buffer = BytesIO()
	workbook.save(buffer)
	frappe.response.filename = filename
	frappe.response.filecontent = buffer.getvalue()
	frappe.response.type = "binary"


def total_row(label_field, label, rows, amount_fields):
	"""Bold row with the sum of each amount column over the given rows."""
	row = {label_field: label, "bold": 1}
	for field in amount_fields:
		row[field] = flt(sum(flt(r.get(field)) for r in rows), 2)
	return row


def invoice_total(invoice):
	"""Bill total in NPR: the rounded total when rounding is on, else the grand total."""
	if not invoice.disable_rounded_total and flt(invoice.base_rounded_total):
		return flt(invoice.base_rounded_total)
	return flt(invoice.base_grand_total)
