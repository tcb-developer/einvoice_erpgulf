# Copyright (c) 2026, erpgulf.com and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class EInvoiceUOM(Document):
	def validate(self):
		self.unit_code = (self.unit_code or "").strip().upper()
		self.unit_name = (self.unit_name or "").strip()

	# The code is the record name, so tidy it before the name is set.
	before_insert = validate


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_einvoice_uom(doctype, txt, searchfield, start, page_len, filters):
	"""Link search for E-Invoice UOM: an exact code or unit name first
	("box" -> XBX before the 26 other codes with "box" in their name), then
	codes and names that start with the text, then the rest."""
	txt = (txt or "").strip()
	like = f"%{txt}%"
	return frappe.db.sql(
		"""
		select name, unit_name from `tabE-Invoice UOM`
		where name like %(like)s or unit_name like %(like)s
		order by
			case
				when name = %(txt)s or unit_name = %(txt)s then 0
				when name like %(start)s then 1
				when unit_name like %(start)s then 2
				else 3
			end,
			length(name), name
		limit %(page_len)s offset %(offset)s
		""",
		{"txt": txt, "like": like, "start": f"{txt}%", "page_len": int(page_len), "offset": int(start)},
	)
