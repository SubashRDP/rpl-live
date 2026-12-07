# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Custom fields for subscription renewal: Estimate, Sales Order and invoice alerts.

Created on every `bench migrate` (after_migrate hook). create_custom_fields only
adds or updates these fields, so running it again is safe.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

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
		"description": "Makes one Estimate 1 month before the end date, one draft Sales Order on the end date, "
		"and emails invoice reminders 5 days before and on each billing date.",
	},
	{
		"fieldname": "custom_estimate_template",
		"fieldtype": "Link",
		"label": "Estimate Template",
		"options": "Document Template",
		"default": "Estimate Chetak Engineering",
		"insert_after": "custom_enable_renewal_alerts",
		"depends_on": "eval:doc.custom_enable_renewal_alerts",
		"mandatory_depends_on": "eval:doc.custom_enable_renewal_alerts",
	},
	{
		"fieldname": "custom_accounts_user",
		"fieldtype": "Link",
		"label": "Accounts User",
		"options": "User",
		"default": "samita@raindropinc.com",
		"insert_after": "custom_estimate_template",
		"depends_on": "eval:doc.custom_enable_renewal_alerts",
		"mandatory_depends_on": "eval:doc.custom_enable_renewal_alerts",
		"description": "Gets all renewal emails: invoice reminders, the Estimate and the Sales Order.",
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
		"options": "Generated Document",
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

PLAN_DETAIL_FIELDS = [
	{
		"fieldname": "custom_annual_rate",
		"fieldtype": "Currency",
		"label": "Annual Rate",
		"insert_after": "qty",
		"in_list_view": 1,
		"description": "Rate for 12 months (per qty). Filled from the plan: Cost x billing periods in a year. You can change it. Used in the Estimate and Sales Order.",
	},
]


def setup_custom_fields():
	create_custom_fields(
		{
			"Subscription": SUBSCRIPTION_FIELDS,
			"Subscription Plan Detail": PLAN_DETAIL_FIELDS,
		},
		update=True,
	)
