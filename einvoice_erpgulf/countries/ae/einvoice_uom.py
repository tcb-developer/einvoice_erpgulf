"""E-Invoice UOM: the unit codes an e-invoice may carry, and the link from
each ERP UOM to one of them (UOM field "E-Invoice Unit Code").

Both steps run on every migrate (after_migrate) and only add what is
missing, so a migrate never changes a code someone has already chosen:

1. import_einvoice_uoms: every code in data/unit_of_measure_codes.json
   (Marmin's unit-of-measure code list, UN/ECE Rec 20 + Rec 21, 2162
   codes; "BX" is not in it, "XBX" is) that is not yet an E-Invoice UOM.
2. map_erp_uoms: each ERP UOM whose E-Invoice Unit Code is empty gets one
   when a match is found (see unit_code_for); UOMs with no match stay
   empty and are tried again on the next migrate.
"""

import json
import os

import frappe
from frappe.utils import now

DOCTYPE = "E-Invoice UOM"
UOM_FIELD = "custom_einvoice_unit_code"
CODE_LIST = os.path.join(os.path.dirname(__file__), "data", "unit_of_measure_codes.json")


def sync_einvoice_uoms():
	"""after_migrate: import the missing codes, then map the unmapped UOMs."""
	if not frappe.db.table_exists(DOCTYPE):
		return
	added = import_einvoice_uoms()
	mapped = map_erp_uoms() if frappe.db.has_column("UOM", UOM_FIELD) else {}
	if added or mapped:
		print(f"E-Invoice UOM: {added} unit codes imported, {len(mapped)} ERP UOMs mapped")
	return added, mapped


def code_list():
	with open(CODE_LIST) as f:
		return [
			{"code": row["code"].strip().upper(), "name": (row.get("name") or "").strip()}
			for row in json.load(f)
			if (row.get("code") or "").strip()
		]


def import_einvoice_uoms():
	"""Insert the codes that are not E-Invoice UOMs yet. Returns how many."""
	existing = set(frappe.get_all(DOCTYPE, pluck="name"))
	new_rows = [row for row in code_list() if row["code"] not in existing]
	if not new_rows:
		return 0
	stamp, user = now(), frappe.session.user or "Administrator"
	frappe.db.bulk_insert(
		DOCTYPE,
		fields=["name", "unit_code", "unit_name", "creation", "modified", "owner", "modified_by"],
		values=[(r["code"], r["code"], r["name"], stamp, stamp, user, user) for r in new_rows],
		ignore_duplicates=True,
	)
	return len(new_rows)


def unit_code_for(uom, units):
	"""The E-Invoice UOM code for an ERP UOM name, or None.

	units: {code: name} of the E-Invoice UOMs. In order:
	1. the code the Marmin e-invoice already sends for it (Nos, Unit, Each,
	   Pcs, Piece -> EA; Box -> XBX; Kg -> KGM ...), so nothing changes for
	   the UOMs in use;
	2. the UOM is itself a code (e.g. "KGM", "SET");
	3. the UOM is a code's name, e.g. "Carton" -> XCT. When a name belongs
	   to several codes ("set": SET and XSX), the UN/ECE Rec 20 code (not
	   starting with X) wins; still more than one -> no match."""
	from einvoice_erpgulf.countries.ae.providers.marmin.adapter import MARMIN_UOM_TO_UNECE_CODE

	key = (uom or "").strip().lower()
	if not key:
		return None
	code = MARMIN_UOM_TO_UNECE_CODE.get(key)
	if code in units:
		return code
	if key.upper() in units:
		return key.upper()
	matches = [c for c, name in units.items() if (name or "").strip().lower() == key]
	if len(matches) > 1:
		matches = [c for c in matches if not c.startswith("X")]
	return matches[0] if len(matches) == 1 else None


def map_erp_uoms():
	"""Fill E-Invoice Unit Code on every ERP UOM where it is empty and a
	match is found. Never touches a UOM that already has a code.
	Returns {uom: code} of what was set."""
	units = dict(frappe.get_all(DOCTYPE, fields=["name", "unit_name"], as_list=True))
	todo = frappe.get_all("UOM", filters={UOM_FIELD: ["is", "not set"]}, pluck="name", order_by="name")
	mapped = {}
	for uom in todo:
		code = unit_code_for(uom, units)
		if code:
			frappe.db.set_value("UOM", uom, UOM_FIELD, code, update_modified=False)
			mapped[uom] = code
	return mapped
