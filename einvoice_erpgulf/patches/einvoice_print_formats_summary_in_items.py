"""Move the VAT breakdown and e-invoice totals into the items table of the
site's own Sales Invoice print formats (after einvoice_print_formats_marmin_fields,
which put them in a separate table under the items).

As the last rows of the items table's tfoot they line up with its columns:
the e-invoice totals start at the Gross Amount column and their amounts sit
in the Net Amount column, whatever the width of the description (asked for on
01 Dec 2026). The column spans are read from the format's own first total row
(<td colspan="5" rowspan=...> ... <td colspan="3" class="text-right">). A
format whose totals rows are laid out differently keeps the separate table.
Safe to run again.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

OLD_SUMMARY_RE = re.compile(r"\n?\{\{\s*einvoice_vat_summary_html\(doc\)\s*\}\}")
FIRST_TOTAL_ROW_RE = re.compile(
	# Jinja lines such as {% set rowcount = ... %} may sit between <tfoot> and the row
	r'<tfoot[^>]*>(?:(?!</tfoot>).)*?<tr>\s*<td colspan="(\d+)" rowspan="[^"]*"[^>]*>.*?<td colspan="(\d+)" class="text-right">',
	re.S,
)
MARKER = "einvoice_vat_summary_rows("


def updated_html(html):
	if MARKER in html:
		return html
	match = FIRST_TOTAL_ROW_RE.search(html)
	if not match:
		return html
	left_cols, label_cols = match.group(1), match.group(2)
	end = html.find("</tfoot>", match.end())
	if end == -1:
		return html
	rows = "    {{ einvoice_vat_summary_rows(doc, %s, %s) }}\n    " % (left_cols, label_cols)
	html = html[:end] + rows + html[end:]
	return OLD_SUMMARY_RE.sub("", html)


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
