# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

import frappe
from hrms.hr.doctype.expense_claim.expense_claim import update_reimbursed_amount


def execute():
	"""Correct Expense Claims left as "Paid" by payments unlinked before
	rpl_live.custom_code.expense_claim was added."""
	claims = frappe.get_all(
		"Unreconcile Payment Entries",
		filters={"docstatus": 1, "reference_doctype": "Expense Claim"},
		pluck="reference_name",
		distinct=True,
	)
	for name in claims:
		if frappe.db.get_value("Expense Claim", name, "docstatus") == 1:
			update_reimbursed_amount(frappe.get_doc("Expense Claim", name))
