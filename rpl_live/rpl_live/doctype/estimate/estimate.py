# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, add_years, getdate, nowdate

from rpl_live.custom_code.estimate.paper import calculate_totals, render_html


class Estimate(Document):
	"""An Estimate template: the text printed on the Estimate paper.
	Each Estimate sent from a Subscription is kept as an Estimate Log."""

	pass


@frappe.whitelist()
def preview_template(doc):
	"""The Estimate paper for this template, filled with sample customer and item data."""
	frappe.has_permission("Estimate", "read", throw=True)
	template = frappe._dict(frappe.parse_json(doc))
	today = getdate(nowdate())

	sample = frappe._dict(template)
	sample.update(
		{
			"name": "EST-SAMPLE",
			"customer_name": "Sample Customer Pvt. Ltd.",
			"customer_address": "Kathmandu",
			"issue_date": today,
			"start_date": add_days(today, 30),
			"valid_through": add_years(add_days(today, 30), 1),
			"discount": 0,
			"items": [
				frappe._dict(
					{"item_name": "Sample Item", "description": "Sample description", "qty": 12, "unit": template.unit, "rate": 10000}
				)
			],
		}
	)
	calculate_totals(sample)
	return render_html(sample)
