"""E-Invoice Settings: E-Invoice Starting Date defaults to 19 Dec 2026 (27 Dec 2026).

The E-Invoice Dashboard counts Not Submitted invoices from this date. Newcom
started e-invoicing on 19 Dec 2026, so an empty field is set to that date.
A date already entered is kept. Safe to run again.
"""

import frappe

DEFAULT_START = "2026-12-19"


def execute():
	frappe.reload_doc("e_invoice", "doctype", "e_invoice_settings")
	row = frappe.db.sql(
		"select value from `tabSingles` where doctype = %s and field = %s",
		("E-Invoice Settings", "einvoice_start_date"),
	)
	current = row[0][0] if row else None
	if not current:
		frappe.db.set_single_value("E-Invoice Settings", "einvoice_start_date", DEFAULT_START)
