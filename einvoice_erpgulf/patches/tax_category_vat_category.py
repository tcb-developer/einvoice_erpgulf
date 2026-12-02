"""VAT Category on Tax Category (Finance, 01 Dec 2026): adds the field (from
the shared fixture, so it exists before the fixtures sync) and fills it for
the UAE output tax categories, only where it is still empty:
VAT Output 5% S, VAT Output RCM AE, VAT Output Zero Rated Z,
VAT Output Out of Scope O. Others stay empty. Safe to run again.
"""

import json
import os

import frappe

FIELD = "Tax Category-custom_vat_category"

CATEGORIES = {
	"VAT Output 5%": "S - Standard rated",
	"VAT Output RCM": "AE - VAT Reverse Charge",
	"VAT Output Zero Rated": "Z - Zero rated",
	"VAT Output Out of Scope": "O - Not subject to VAT",
}


def _field_definition():
	path = os.path.join(frappe.get_app_path("einvoice_erpgulf"), "fixtures", "custom_field.json")
	with open(path) as f:
		return next(d for d in json.load(f) if d.get("name") == FIELD)


def execute():
	if not frappe.db.exists("Custom Field", FIELD):
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

		field = {
			k: v
			for k, v in _field_definition().items()
			if k not in ("doctype", "name", "modified", "creation", "owner", "modified_by", "docstatus", "idx", "dt")
		}
		create_custom_fields({"Tax Category": [field]}, update=True)

	for name, label in CATEGORIES.items():
		if frappe.db.exists("Tax Category", name) and not frappe.db.get_value("Tax Category", name, "custom_vat_category"):
			frappe.db.set_value("Tax Category", name, "custom_vat_category", label, update_modified=False)
	frappe.clear_cache(doctype="Tax Category")
