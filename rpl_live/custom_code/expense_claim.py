# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

import frappe
from hrms.hr.doctype.expense_claim.expense_claim import update_reimbursed_amount


def update_claims_after_unlink(doc, method=None):
	"""Recalculate Expense Claims when a payment is unlinked from them.

	HRMS does this itself only from 15.53.0. Before that the claim keeps its old
	reimbursed amount and stays "Paid" with nothing paid against it.
	"""
	claims = {
		row.reference_name
		for row in doc.allocations
		if row.reference_doctype == "Expense Claim" and row.reference_name
	}
	for name in sorted(claims):
		update_reimbursed_amount(frappe.get_doc("Expense Claim", name))
