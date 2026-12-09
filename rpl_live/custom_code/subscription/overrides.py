# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.subscription.subscription import Subscription


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_accounts_users(doctype, txt, searchfield, start, page_len, filters):
	"""Enabled users who have the Accounts User role, for the Accounts User dropdown."""
	return frappe.db.sql(
		"""
		select distinct u.name, u.full_name
		from `tabUser` u
		join `tabHas Role` r on r.parent = u.name and r.parenttype = 'User'
		where r.role = 'Accounts User'
			and u.enabled = 1
			and u.user_type = 'System User'
			and (u.name like %(txt)s or u.full_name like %(txt)s)
		order by u.name
		limit %(start)s, %(page_len)s
		""",
		{"txt": f"%{txt}%", "start": start, "page_len": page_len},
	)


class RPLSubscription(Subscription):
	def validate(self):
		super().validate()
		self.validate_renewal_settings()

	def validate_renewal_settings(self):
		"""Renewal alerts need a customer, an end date, an Accounts User with the role and a plan Cost on every row."""
		if not self.get("custom_enable_renewal_alerts"):
			return

		if self.party_type != "Customer":
			frappe.throw(_("Renewal Alerts work only for Customer subscriptions."))

		if not self.end_date:
			frappe.throw(_("Subscription End Date is required when Renewal Alerts are enabled."))

		if self.custom_accounts_user and "Accounts User" not in frappe.get_roles(self.custom_accounts_user):
			frappe.throw(
				_("{0} does not have the Accounts User role.").format(frappe.bold(self.custom_accounts_user))
			)

		for row in self.plans:
			if flt(frappe.db.get_value("Subscription Plan", row.plan, "cost")) <= 0:
				frappe.throw(
					_("Row {0}: plan {1} needs a Cost when Renewal Alerts are enabled.").format(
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
