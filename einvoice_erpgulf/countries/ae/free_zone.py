"""Free Zone (Jebel Ali) rule and the Transaction Types the system sets,
read from E-Invoice Settings > Free Trade Zone and Exports.

An invoice is issued from a Free Zone when its Place of Supply is one of
the Free Zone Places of Supply, or any line comes from one of the Free Zone
Warehouses (or a warehouse under one). Such an invoice is a Commercial
Invoice and, while "Set Free Trade Zone Automatically" is on, gets the
Transaction Type Free Trade Zone. Until 30 Dec 2026 the lists were fixed in
code (Finance, 30 Nov 2026: "Place of supply or MFC WH"); the patch
einvoice_free_zone_settings copied them into the settings.
"""

import frappe
from frappe.utils import cint

SETTINGS = "E-Invoice Settings"
FREE_TRADE_ZONE = "Free Trade Zone"
EXPORTS = "Exports"


def _settings():
	return frappe.get_cached_doc(SETTINGS)


def free_zone_places():
	"""Upper-cased Places of Supply that mark a Free Zone invoice."""
	return {
		(row.place_of_supply or "").strip().upper()
		for row in _settings().get("free_zone_places_of_supply") or []
		if (row.place_of_supply or "").strip()
	}


def free_zone_warehouses():
	"""Free Zone Warehouses with every warehouse under a listed group."""
	from frappe.utils.nestedset import get_descendants_of

	names = set()
	for row in _settings().get("free_zone_warehouses") or []:
		if not row.warehouse:
			continue
		names.add(row.warehouse)
		if frappe.get_cached_value("Warehouse", row.warehouse, "is_group"):
			names.update(get_descendants_of("Warehouse", row.warehouse, ignore_permissions=True))
	return names


def auto_transaction_types():
	"""Transaction Types the system sets on a draft Sales Invoice."""
	settings = _settings()
	return [
		name
		for name, on in (
			(FREE_TRADE_ZONE, settings.get("auto_free_trade_zone")),
			(EXPORTS, settings.get("auto_exports")),
		)
		if cint(on)
	]

