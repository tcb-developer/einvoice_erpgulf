"""E-Invoice Provider Settings can be loaded with Data Import (18 Dec 2026).

The doctype now has Allow Import and System Manager has the Import right.
Sites that already hold Custom DocPerm rows for this doctype (Role
Permissions Manager, or Frappe's own Report Exporter patch) ignore the
standard permissions, so the Import right is also set on the System Manager
Custom DocPerm row there. Sites without Custom DocPerm rows use the standard
permissions and need nothing more. Safe to run again.
"""

import frappe

DOCTYPE = "E-Invoice Provider Settings"


def execute():
	frappe.reload_doc("e_invoice", "doctype", "e_invoice_provider_settings")

	if frappe.db.exists("Custom DocPerm", {"parent": DOCTYPE}):
		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": DOCTYPE, "role": "System Manager", "permlevel": 0},
			pluck="name",
		)
		for name in rows:
			frappe.db.set_value("Custom DocPerm", name, "import", 1, update_modified=False)

	frappe.clear_cache(doctype=DOCTYPE)
