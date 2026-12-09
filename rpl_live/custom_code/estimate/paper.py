# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""The Estimate paper: one fixed layout (same as the "Estimate Chetak Engineering"
Document Template), filled from an Estimate template's text fields and an Estimate Log.

The PDF is built with the Document Generator helpers, so it looks the same as the
Document Generator estimate and never goes through Frappe's print page.
"""

import frappe
from frappe.utils import flt, getdate

from rpl_live.custom_code.document_generator.api import _NORMAL_MARGINS
from rpl_live.custom_code.document_generator.pdf import build_pdf
from rpl_live.custom_code.document_generator.providers import company_info, money
from rpl_live.custom_code.document_generator.styles import wrap_document

# Text fields copied from the Estimate template into each Estimate Log.
TEXT_FIELDS = (
	"heading",
	"company_address",
	"unit",
	"payment_terms",
	"payment_frequency",
	"currency_text",
	"agreement",
	"customer_reference",
	"closing_note",
)

VAT_RATE = 0.13
HEADER_HEIGHT_MM = 42


def calculate_totals(doc):
	"""Row Amount = Qty x Rate; Taxable = Total - Discount; VAT = 13% of Taxable."""
	for row in doc.get("items") or []:
		row.amount = flt(flt(row.qty) * flt(row.rate), 2)
	doc.total = flt(sum(flt(row.amount) for row in doc.get("items") or []), 2)
	doc.taxable = flt(doc.total - flt(doc.get("discount")), 2)
	doc.vat = flt(doc.taxable * VAT_RATE, 2)
	doc.grand_total = flt(doc.taxable + doc.vat, 2)


def render_html(doc):
	"""Full HTML page of the Estimate paper (used for the PDF and the previews)."""
	context = {
		"doc": doc,
		"co": company_info(doc.get("company")),
		"money": money,
		"qty_text": qty_text,
		"dates": {
			"issued": short_date(doc.get("issue_date")),
			"start": long_date(doc.get("start_date")),
			"valid": long_date(doc.get("valid_through")),
		},
	}
	header = frappe.render_template("rpl_live/templates/estimate/estimate_header.html", context)
	body = frappe.render_template("rpl_live/templates/estimate/estimate_body.html", context)
	return wrap_document(body, header, "", HEADER_HEIGHT_MM, 0)


def render_pdf(doc):
	return build_pdf(render_html(doc), orientation="Portrait", margins=_NORMAL_MARGINS, footer=False)


def short_date(value):
	"""08 DEC 2026"""
	return getdate(value).strftime("%d %b %Y").upper() if value else ""


def long_date(value):
	"""8<sup>th</sup> DEC, 2026"""
	if not value:
		return ""
	d = getdate(value)
	if 10 < d.day % 100 < 14:
		suffix = "th"
	else:
		suffix = {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
	return f"{d.day}<sup>{suffix}</sup> {d.strftime('%b, %Y').upper()}"


def qty_text(qty):
	"""12.0 -> 12, 1.5 -> 1.5"""
	return f"{flt(qty):,.2f}".rstrip("0").rstrip(".")
