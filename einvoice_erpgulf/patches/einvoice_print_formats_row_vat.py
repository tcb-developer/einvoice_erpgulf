"""Sales Invoice prints: each item line's VAT Amount (and the Net / Gross
Amount built from it) comes from the row's own Item Tax Template (31 Dec 2026,
CN-2026-07343).

ERPNext's UAE regional code fills an item row's tax_rate / tax_amount per item
code, so when the same item is on two rows with different templates (VAT 5%
and VAT RCM) both rows print 0% and VAT 0.00 although the document's VAT
total includes the 5% row.

In the items table (the row cells after {{ einvoice_line_tax_rate(doc, row, X) }},
up to the end of that table row) every row.tax_amount becomes
einvoice_line_vat_amount(doc, row, row.tax_amount). The Tax Rate cell itself
already takes the row's own rate in einvoice_line_tax_rate.

Formats that group rows by item code and warehouse (the "Without Batch"
formats) also take each row's rate and VAT from the same helpers, and rows on
different Item Tax Templates are no longer merged into one line.

The totals and the VAT summary under the table are not touched. Safe to run
again: a format that already has the helper is skipped.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

MARKER = "einvoice_line_vat_amount("
RATE_CELL_RE = re.compile(r"einvoice_line_tax_rate\(\s*doc\s*,\s*row\s*,")
TAX_AMOUNT_RE = re.compile(r"\brow\.tax_amount\b")
VAT_CALL = "einvoice_line_vat_amount(doc, row, row.tax_amount)"

GROUP_KEY_RE = re.compile(r"row\.item_code\s*\+\s*\(\s*row\.warehouse\s+or\s+''\s*\)(?!\s*\+)")
GROUP_RATE_RE = re.compile(r"'tax_rate'\s*:\s*row\.tax_rate\s*\|\s*float\s+or\s+0")
GROUP_AMOUNT_RE = re.compile(r"row\.tax_amount\s*\|\s*float")


def _grouping(html):
	"""The (start, end) of the block that groups rows into combined_items, or None."""
	start = html.find("{% set combined_items = {} %}")
	if start < 0:
		return None
	end = html.find("{% endfor %}", start)
	return (start, end) if end > 0 else None


def updated_html(html):
	"""The Sales Invoice format HTML with row-level VAT (unchanged when it
	already has it or its items table is not recognised)."""
	if MARKER in html:
		return html
	cell = RATE_CELL_RE.search(html)
	if not cell:
		return html
	row_end = html.find("</tr>", cell.end())
	foot = html.find("<tfoot", cell.end())
	if row_end < 0 or (0 <= foot < row_end):
		return html
	cells = html[cell.end() : row_end]
	if not TAX_AMOUNT_RE.search(cells):
		return html
	html = html[: cell.end()] + TAX_AMOUNT_RE.sub(VAT_CALL, cells) + html[row_end:]

	block = _grouping(html)
	if block:
		start, end = block
		part = html[start:end]
		part = GROUP_KEY_RE.sub("row.item_code + (row.warehouse or '') + (row.item_tax_template or '')", part)
		part = GROUP_RATE_RE.sub("'tax_rate': einvoice_line_tax_rate(doc, row, row.tax_rate or 0)|float", part)
		part = GROUP_AMOUNT_RE.sub(VAT_CALL + "|float", part)
		html = html[:start] + part + html[end:]
	return html


def execute(dry_run=False):
	changed = []
	for row in candidates():
		if row.doc_type != "Sales Invoice":
			continue
		html = frappe.db.get_value("Print Format", row.name, "html") or ""
		new_html = updated_html(html)
		if new_html == html:
			continue
		changed.append(row.name)
		if not dry_run:
			doc = frappe.get_doc("Print Format", row.name)
			doc.html = new_html
			doc.flags.ignore_permissions = True
			doc.save()
	return changed
