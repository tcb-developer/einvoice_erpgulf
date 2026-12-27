"""Database indexes on the Sales Invoice e-invoice status fields (27 Dec 2026).

The E-Invoice Dashboard and the E-Invoice Sales Register filter Sales Invoices
by E-Invoice Status, Reporting Status and E-Invoice Send Attempts; without an
index each such query scanned every invoice. The custom fields now have
search_index set; this patch adds the indexes at once. Safe to run again.
"""

import frappe

DOCTYPE = "Sales Invoice"
FIELDS = ("custom_einvoice_status", "custom_reporting_status", "custom_einvoice_send_attempts")


def execute():
	for field in FIELDS:
		if not frappe.db.has_column(DOCTYPE, field):
			continue
		frappe.db.add_index(DOCTYPE, [field])
		frappe.db.set_value("Custom Field", {"dt": DOCTYPE, "fieldname": field}, "search_index", 1, update_modified=False)
