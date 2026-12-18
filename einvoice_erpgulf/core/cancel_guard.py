"""Refuse "Cancel All" up front for a document that cannot be cancelled (Newcom, 18 Dec 2026).

Cancelling a document with submitted linked documents (Sales Invoice ->
POD Entry, Trip Details, ...) runs in two steps in the desk: Frappe first
cancels every linked document (frappe.desk.form.linked_with.cancel_all_linked_docs,
committed in its own request) and only then cancels the document itself. When
the e-invoice rules then refuse the invoice (before_cancel: already reported,
being sent, retry pending), the linked documents stay cancelled and the
invoice does not.

The desk asks get_submitted_linked_docs before it offers "Cancel All", so the
same e-invoice cancel checks run here first: when the document cannot be
cancelled the user gets that message straight away and nothing is cancelled.
"""

import frappe
from frappe.desk.form import linked_with

# the before_cancel check of each document type (see doc_events in hooks.py)
CANCEL_CHECKS = {
	"Sales Invoice": "einvoice_erpgulf.core.validation.block_cancel_if_reported",
	"Purchase Invoice": "einvoice_erpgulf.core.validation.block_cancel_if_reported",
	"Journal Entry": "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.before_cancel",
}


@frappe.whitelist()
def get_submitted_linked_docs(doctype, name, ignore_doctypes_on_cancel_all=None):
	check = CANCEL_CHECKS.get(doctype)
	if check:
		frappe.has_permission(doctype, doc=name, throw=True)
		doc = frappe.get_doc(doctype, name)
		if doc.docstatus == 1:
			frappe.get_attr(check)(doc)
	return linked_with.get_submitted_linked_docs(doctype, name, ignore_doctypes_on_cancel_all)
