"""Move the VAT breakdown and bank details out of the items table
(Finance, 02 Dec 2026).

einvoice_print_formats_totals_in_items put {{ einvoice_vat_breakdown_rows(...) }}
as the last rows of the items table's tfoot. When the page broke there, the PDF
repeated the items table header on the next page above the VAT table, and the
bank details had no padding. Now the call is removed from the tfoot and
{{ einvoice_summary_block(doc[, 0]) }} is added right after the items table:
the VAT breakdown (left) and a Payment Details box with the Payment Mode and
the company's bank details (right), kept together on one page.

", 0" (formats that print their own bank block) is kept. A format where the
call is not directly followed by </tfoot></table> is left as it is. Safe to
run again.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

CALL_RE = re.compile(
	r"[ \t]*\{\{\s*einvoice_vat_breakdown_rows\(doc,\s*\d+,\s*\d+(?P<bank>,\s*0)?\)\s*\}\}[ \t]*\n?"
	r"(?P<close>\s*</tfoot>\s*</table>)"
)
MARKER = "einvoice_summary_block("


def updated_html(html):
	if MARKER in html:
		return html
	match = CALL_RE.search(html)
	if not match:
		return html
	bank = ", 0" if match.group("bank") else ""
	block = "\n{{ einvoice_summary_block(doc%s) }}" % bank
	return html[: match.start()] + match.group("close").lstrip("\n") + block + html[match.end() :]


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
