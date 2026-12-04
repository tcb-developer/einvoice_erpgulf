"""Database index on the Marmin document ID (custom_document_id) of Sales
Invoice, Journal Entry and Purchase Invoice (04 Dec 2026).

The Marmin webhook finds the document by this ID; without an index a Sales
Invoice lookup scanned the whole table (about 5 seconds on 50,000 invoices),
which made the webhook answer too slowly. The custom fields now have
search_index set; this patch adds the index at once. Safe to run again.
"""

import frappe

DOCTYPES = ("Sales Invoice", "Journal Entry", "Purchase Invoice")
FIELD = "custom_document_id"


def execute():
	for doctype in DOCTYPES:
		if not frappe.db.has_column(doctype, FIELD):
			continue
		frappe.db.add_index(doctype, [FIELD])
		frappe.db.set_value("Custom Field", {"dt": doctype, "fieldname": FIELD}, "search_index", 1, update_modified=False)
