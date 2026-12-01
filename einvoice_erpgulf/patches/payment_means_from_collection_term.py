"""Payment Means Code moves from the Company to the Payment Collection Term
(Finance, 01 Dec 2026).

- Removes the Company field Default Payment Means Code.
- Adds Payment Means Code to Payment Collection Term (from the shared
  fixture, so it exists before the fixtures sync) and fills it for the terms
  Finance mapped: COD 10 - In cash; ADVANCE and PAYMENT ON DUE DATE
  30 - Credit transfer; PDC on delivery / within 7 days / within 15 days
  20 - Cheque. Other terms stay empty for Finance to set; a code already
  set is kept. Safe to run again.
"""

import json
import os

import frappe

COMPANY_FIELD = "Company-custom_default_payment_means_code"
TERM_FIELD = "Payment Collection Term-custom_payment_means_code"

TERM_CODES = {
	"COD": "10 - In cash",
	"ADVANCE": "30 - Credit transfer",
	"PAYMENT ON DUE DATE": "30 - Credit transfer",
	"PDC ON DELIVERY": "20 - Cheque",
	"PDC WITHIN 7 DAYS": "20 - Cheque",
	"PDC WITHIN 15 DAYS": "20 - Cheque",
	"PDC to be collected with in 7 DAYS": "20 - Cheque",
	"PDC to be collected with in 15 DAYS": "20 - Cheque",
}


def _term_field_definition():
	path = os.path.join(frappe.get_app_path("einvoice_erpgulf"), "fixtures", "custom_field.json")
	with open(path) as f:
		return next(d for d in json.load(f) if d.get("name") == TERM_FIELD)


def execute():
	if frappe.db.exists("Custom Field", COMPANY_FIELD):
		frappe.delete_doc("Custom Field", COMPANY_FIELD, ignore_permissions=True, force=True)
	frappe.db.delete("Property Setter", {"doc_type": "Company", "field_name": "custom_default_payment_means_code"})

	if not frappe.db.exists("DocType", "Payment Collection Term"):
		return
	if not frappe.db.exists("Custom Field", TERM_FIELD):
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

		field = {
			k: v
			for k, v in _term_field_definition().items()
			if k not in ("doctype", "name", "modified", "creation", "owner", "modified_by", "docstatus", "idx", "dt")
		}
		create_custom_fields({"Payment Collection Term": [field]}, update=True)

	for term, code in TERM_CODES.items():
		if frappe.db.exists("Payment Collection Term", term) and not frappe.db.get_value(
			"Payment Collection Term", term, "custom_payment_means_code"
		):
			frappe.db.set_value("Payment Collection Term", term, "custom_payment_means_code", code, update_modified=False)
	frappe.clear_cache(doctype="Company")
	frappe.clear_cache(doctype="Payment Collection Term")
