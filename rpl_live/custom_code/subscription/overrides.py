# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext.accounts.doctype.subscription.subscription import Subscription

PERIODS_PER_YEAR = {"Day": 365, "Week": 52, "Month": 12, "Year": 1}


@frappe.whitelist()
def get_annual_rate(plan):
	"""Plan price for 12 months.

	Fixed Rate: Cost is for one billing period, so Cost x billing periods in a year
	(e.g. Month x 6 -> Cost x 2). Monthly Rate: Cost x 12.
	Based On Price List: returns 0, the user types the rate.
	"""
	p = frappe.db.get_value(
		"Subscription Plan",
		plan,
		["price_determination", "cost", "billing_interval", "billing_interval_count"],
		as_dict=True,
	)
	if not p:
		return 0
	if p.price_determination == "Monthly Rate":
		return flt(p.cost * 12, 2)
	if p.price_determination != "Fixed Rate":
		return 0

	periods_per_year = PERIODS_PER_YEAR.get(p.billing_interval, 12) / (cint(p.billing_interval_count) or 1)
	return flt(flt(p.cost) * periods_per_year, 2)


class RPLSubscription(Subscription):
	def validate(self):
		super().validate()
		self.set_missing_annual_rates()
		self.validate_renewal_settings()

	def set_missing_annual_rates(self):
		"""Fill an empty Annual Rate from the plan. A rate the user typed is kept."""
		for row in self.plans:
			if row.plan and not flt(row.get("custom_annual_rate")):
				row.custom_annual_rate = get_annual_rate(row.plan)

	def validate_renewal_settings(self):
		"""Renewal alerts need a customer, an end date and an annual rate on every plan row."""
		if not self.get("custom_enable_renewal_alerts"):
			return

		if self.party_type != "Customer":
			frappe.throw(_("Renewal Alerts work only for Customer subscriptions."))

		if not self.end_date:
			frappe.throw(_("Subscription End Date is required when Renewal Alerts are enabled."))

		for row in self.plans:
			if flt(row.get("custom_annual_rate")) <= 0:
				frappe.throw(
					_("Row {0}: Annual Rate is required for plan {1} when Renewal Alerts are enabled.").format(
						row.idx, frappe.bold(row.plan)
					)
				)

	def create_invoice(self, from_date=None, to_date=None, posting_date=None):
		"""Never create a Sales or Purchase Invoice from a Subscription.

		ERPNext calls this from its daily subscription job, the "Fetch Subscription
		Updates" button and on cancel. Invoices are made by hand instead.
		"""
		frappe.msgprint(_("Invoices are not created from Subscriptions. Please create the invoice manually."))
		return None
