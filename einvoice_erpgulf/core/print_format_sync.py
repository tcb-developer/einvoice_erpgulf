"""Keep the site's own Sales Invoice / Journal Entry print formats e-invoice ready
on every migrate (Newcom, 18 Dec 2026).

The e-invoice lines are added to the site's print formats (records made on the
site, not shipped by an app) by the einvoice_print_formats* patches. A patch
runs only once per site, so a format created, re-imported or reset after those
patches ran never got the e-invoice details.

After every migrate this applies the same steps, in the same order, to each
such format that has no e-invoice content yet ("einvoice_" nowhere in its
HTML). Formats that already have it are never touched: running the steps
again on an updated format would add some blocks twice.
"""

import frappe

from einvoice_erpgulf.patches import (
	einvoice_print_formats,
	einvoice_print_formats_address_spacing,
	einvoice_print_formats_marmin_fields,
	einvoice_print_formats_row_vat,
	einvoice_print_formats_summary_block,
	einvoice_print_formats_summary_in_items,
	einvoice_print_formats_summary_terms,
	einvoice_print_formats_tax_type_columns,
	einvoice_print_formats_totals_in_items,
)

MARKER = "einvoice_"

# same order as patches.txt
SALES_INVOICE_STEPS = (
	einvoice_print_formats_marmin_fields.updated_html,
	einvoice_print_formats_summary_in_items.updated_html,
	einvoice_print_formats_address_spacing.updated_html,
	einvoice_print_formats_totals_in_items.updated_html,
	einvoice_print_formats_summary_block.updated_html,
	einvoice_print_formats_summary_terms.updated_html,
	einvoice_print_formats_tax_type_columns.updated_html,
	einvoice_print_formats_row_vat.updated_html,
)


def updated_html(doc_type, html):
	"""All e-invoice steps applied to a format without e-invoice content."""
	html = einvoice_print_formats.updated_html(doc_type, html)
	if doc_type == "Sales Invoice":
		for step in SALES_INVOICE_STEPS:
			html = step(html)
	else:
		html = einvoice_print_formats_marmin_fields.bold_party_labels(html)
	return html


def sync_print_formats(dry_run=False):
	"""Names of the formats updated (or that would be, with dry_run)."""
	changed = []
	for row in einvoice_print_formats.candidates():
		html = frappe.db.get_value("Print Format", row.name, "html") or ""
		if not html.strip() or MARKER in html:
			continue
		new_html = updated_html(row.doc_type, html)
		if MARKER not in new_html:
			continue  # layout the steps do not recognise: leave it as it is
		changed.append(row.name)
		if not dry_run:
			doc = frappe.get_doc("Print Format", row.name)
			doc.html = new_html
			doc.flags.ignore_permissions = True
			doc.save()
	return changed


def after_migrate():
	try:
		changed = sync_print_formats()
	except Exception:
		frappe.log_error(title="E-invoice print format sync failed")
		return
	if changed:
		print("E-invoice details added to print formats: " + ", ".join(changed))
