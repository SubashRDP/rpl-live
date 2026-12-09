# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Custom fields for subscription renewal: Estimate, Sales Order and invoice alerts.

Created on every `bench migrate` (after_migrate hook). create_custom_fields only
adds or updates these fields, so running it again is safe.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

DEFAULT_ESTIMATE_TEMPLATE = "Estimate Template"

SUBSCRIPTION_FIELDS = [
	{
		"fieldname": "custom_renewal_section",
		"fieldtype": "Section Break",
		"label": "Renewal & Alerts",
		"insert_after": "cancel_at_period_end",
		"collapsible": 0,
	},
	{
		"fieldname": "custom_enable_renewal_alerts",
		"fieldtype": "Check",
		"label": "Enable Renewal Alerts",
		"default": "0",
		"insert_after": "custom_renewal_section",
		"description": "Makes and emails one Estimate 1 month before the end date, makes one draft Sales Order "
		"on the end date, and sends bell notifications for the Sales Order and for invoices "
		"(5 days before and on each billing date).",
	},
	{
		"fieldname": "custom_estimate_template",
		"fieldtype": "Link",
		"label": "Estimate Template",
		"options": "Estimate",
		"default": DEFAULT_ESTIMATE_TEMPLATE,
		"insert_after": "custom_enable_renewal_alerts",
		"depends_on": "eval:doc.custom_enable_renewal_alerts",
		"mandatory_depends_on": "eval:doc.custom_enable_renewal_alerts",
		"description": "The text printed on the Estimate comes from this template.",
	},
	{
		"fieldname": "custom_accounts_user",
		"fieldtype": "Link",
		"label": "Accounts User",
		"options": "User",
		"default": "",
		"insert_after": "custom_estimate_template",
		"depends_on": "eval:doc.custom_enable_renewal_alerts",
		"mandatory_depends_on": "eval:doc.custom_enable_renewal_alerts",
		"description": "Gets the Estimate email, and bell notifications for the Sales Order and invoice reminders.",
	},
	{
		"fieldname": "custom_renewal_column",
		"fieldtype": "Column Break",
		"insert_after": "custom_accounts_user",
	},
	{
		"fieldname": "custom_estimate",
		"fieldtype": "Link",
		"label": "Estimate",
		"options": "Estimate Log",
		"read_only": 1,
		"no_copy": 1,
		"insert_after": "custom_renewal_column",
		"depends_on": "eval:doc.custom_enable_renewal_alerts",
	},
	{
		"fieldname": "custom_sales_order",
		"fieldtype": "Link",
		"label": "Sales Order",
		"options": "Sales Order",
		"read_only": 1,
		"no_copy": 1,
		"insert_after": "custom_estimate",
		"depends_on": "eval:doc.custom_enable_renewal_alerts",
	},
]

# Sales Order -> Subscription Plan. Lets the plan's Connections list its Sales Orders
# (see dashboard.py). Filled by the renewal job; can also be set by hand.
SALES_ORDER_FIELDS = [
	{
		"fieldname": "custom_subscription_plan",
		"fieldtype": "Link",
		"label": "Subscription Plan",
		"options": "Subscription Plan",
		"insert_after": "customer_name",
		"no_copy": 1,
		"in_standard_filter": 1,
	},
]


def setup_custom_fields():
	create_custom_fields(
		{
			"Subscription": SUBSCRIPTION_FIELDS,
			"Sales Order": SALES_ORDER_FIELDS,
		},
		update=True,
	)
	fill_sales_order_plans()
	remove_old_fields()
	create_default_estimate_template()
	clear_old_estimate_links()


def fill_sales_order_plans():
	"""Renewal Sales Orders made before the Subscription Plan field existed: set it from
	the Subscription that made them (its first plan). Only empty values are filled."""
	rows = frappe.db.sql(
		"""
		select s.name as subscription, s.custom_sales_order as sales_order
		from `tabSubscription` s
		join `tabSales Order` so on so.name = s.custom_sales_order
		where ifnull(so.custom_subscription_plan, '') = ''
		""",
		as_dict=True,
	)
	for row in rows:
		plan = first_plan(row.subscription)
		if plan:
			frappe.db.set_value(
				"Sales Order", row.sales_order, "custom_subscription_plan", plan, update_modified=False
			)


def first_plan(subscription):
	"""The plan in the first row of the Subscription's Plans table."""
	return frappe.db.get_value(
		"Subscription Plan Detail",
		{"parent": subscription, "parenttype": "Subscription"},
		"plan",
		order_by="idx asc",
	)


def remove_old_fields():
	"""Annual Rate on the Plans table is no longer used (Estimate and Sales Order use the plan Cost)."""
	name = "Subscription Plan Detail-custom_annual_rate"
	if frappe.db.exists("Custom Field", name):
		frappe.delete_doc("Custom Field", name, ignore_permissions=True)


def create_default_estimate_template():
	"""Make the default "Estimate Template" once (same text as the Chetak Engineering estimate). Its text is the Estimate field defaults.
	Later edits in the UI are kept (it is not a fixture)."""
	if frappe.db.exists("Estimate", DEFAULT_ESTIMATE_TEMPLATE):
		return
	company = "Raindrop Inc. Private Limited"
	if not frappe.db.exists("Company", company):
		company = frappe.defaults.get_global_default("company")
	if not company:
		return
	frappe.get_doc(
		{"doctype": "Estimate", "template_name": DEFAULT_ESTIMATE_TEMPLATE, "company": company}
	).insert(ignore_permissions=True)


def clear_old_estimate_links():
	"""Fix values left from the Document Generator days, when these fields linked to
	Document Template and Generated Document. Otherwise the Subscription could not be saved
	(link not found) and the daily job could not make the Estimate.

	- Estimate Template: an old or missing value is set to the default "Estimate Template"
	  (only on subscriptions with Renewal Alerts on, when that template exists).
	- Estimate: an old value that is not an Estimate Log is cleared.
	"""
	if frappe.db.exists("Estimate", DEFAULT_ESTIMATE_TEMPLATE):
		frappe.db.sql(
			"""
			update `tabSubscription` set custom_estimate_template = %s
			where custom_enable_renewal_alerts = 1
				and ifnull(custom_estimate_template, '') not in (select name from `tabEstimate`)
			""",
			DEFAULT_ESTIMATE_TEMPLATE,
		)

	frappe.db.sql(
		"""
		update `tabSubscription` set custom_estimate_template = null
		where ifnull(custom_estimate_template, '') != ''
			and custom_estimate_template not in (select name from `tabEstimate`)
		"""
	)
	frappe.db.sql(
		"""
		update `tabSubscription` set custom_estimate = null
		where ifnull(custom_estimate, '') != ''
			and custom_estimate not in (select name from `tabEstimate Log`)
		"""
	)
