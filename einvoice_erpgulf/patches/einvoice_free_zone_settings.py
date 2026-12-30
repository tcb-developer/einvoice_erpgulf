"""E-Invoice Settings > Free Trade Zone and Exports: copy the Free Zone rule
that was fixed in code until 30 Dec 2026, so nothing changes on migrate.

- Places of Supply JABEL ALI, JAFZA and Jebel Ali, UAE.
- Every warehouse whose name starts with "MFC " (the old prefix rule).
- Set Free Trade Zone Automatically and Set Exports Automatically on.

Rows are written directly: saving the settings would also run the checks
on the other sections. A site that already has Free Zone rows is left as
it is.
"""

import frappe

SETTINGS = "E-Invoice Settings"
PLACES = ("JABEL ALI", "JAFZA", "Jebel Ali, UAE")


def execute():
	if not frappe.db.table_exists("E-Invoice Free Zone Place") or not frappe.db.table_exists(
		"E-Invoice Free Zone Warehouse"
	):
		return
	settings = frappe.get_single(SETTINGS)
	if not settings.get("free_zone_places_of_supply") and not settings.get("free_zone_warehouses"):
		warehouses = frappe.get_all("Warehouse", filters={"name": ["like", "MFC %"]}, pluck="name", order_by="name asc")
		for idx, place in enumerate(PLACES, 1):
			_insert_row("E-Invoice Free Zone Place", "free_zone_places_of_supply", idx, {"place_of_supply": place})
		for idx, warehouse in enumerate(warehouses, 1):
			_insert_row("E-Invoice Free Zone Warehouse", "free_zone_warehouses", idx, {"warehouse": warehouse})
	frappe.db.set_single_value(SETTINGS, {"auto_free_trade_zone": 1, "auto_exports": 1})
	frappe.clear_document_cache(SETTINGS, SETTINGS)


def _insert_row(doctype, parentfield, idx, values):
	row = frappe.get_doc(
		{"doctype": doctype, "parent": SETTINGS, "parenttype": SETTINGS, "parentfield": parentfield, "idx": idx, **values}
	)
	row.db_insert()
