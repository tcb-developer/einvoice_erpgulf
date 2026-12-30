"""Prints of a company with e-invoicing switched off show no e-invoice fields.

A print format without its own HTML (Standard, or a builder format such as
"Sales Invoice Return") prints every visible field, so this app's fields
(Document ID "Not Submitted", E-Invoice Status, VAT Category, Transaction Type
Code...) would appear on the invoices of a company that does not e-invoice.
before_print hides them on the copy being printed; nothing is saved. A
document that already has an e-invoice keeps them.
"""

import frappe

ENABLED_FIELD = "custom_einvoice_enabled"


def _einvoice_fieldnames(doctype):
	cache = getattr(frappe.local, "einvoice_print_fieldnames", None)
	if cache is None:
		cache = frappe.local.einvoice_print_fieldnames = {}
	if doctype not in cache:
		cache[doctype] = set(
			frappe.get_all("Custom Field", filters={"dt": doctype, "module": "E-Invoice"}, pluck="fieldname")
		)
	return cache[doctype]


def _has_einvoice(doc):
	document_id = (doc.get("custom_document_id") or "").strip()
	return bool(document_id) and document_id.upper() != "NOT SUBMITTED"


def hide_einvoice_fields_when_off(doc, method=None, print_settings=None):
	"""before_print on Sales Invoice and Journal Entry."""
	company = doc.get("company")
	if _has_einvoice(doc) or (company and frappe.get_cached_value("Company", company, ENABLED_FIELD)):
		return
	_hide_on_print(doc)


def hide_purchase_einvoice_fields_when_off(doc, method=None, print_settings=None):
	"""before_print on Purchase Invoice: its own Company switch (Send Purchase
	Invoices for E-Invoicing, on top of the Company's e-invoicing)."""
	from einvoice_erpgulf.core.validation import purchase_einvoicing_enabled

	if _has_einvoice(doc) or purchase_einvoicing_enabled(doc.get("company")):
		return
	_hide_on_print(doc)


def _hide_on_print(doc):
	names = _einvoice_fieldnames(doc.doctype)
	if not names:
		return
	original = doc.is_print_hide

	def is_print_hide(fieldname, df=None, for_print=True):
		if fieldname in names:
			return True
		return original(fieldname, df, for_print)

	doc.is_print_hide = is_print_hide
