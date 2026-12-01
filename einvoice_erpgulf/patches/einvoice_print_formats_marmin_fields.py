"""Add the rest of the e-invoice's fields to the site's own Sales Invoice print
formats (after einvoice_print_formats, which added the e-invoice lines):

- VAT% cell {{ row.tax_rate or 0 }} -> {{ einvoice_line_vat(doc, row, row.tax_rate or 0) }}:
  the same value with the line's e-invoice Tax Category under it (e.g. "S - 5%").
- Under BILL FROM (after the company TRN): the e-invoice email and the
  company's legal registration (number, type, authority).
- Under BILL TO (after the Customer TRN): the customer's legal registration.
- Under the items table: the VAT breakdown by Tax Category and the e-invoice
  totals.
- The BILL FROM: / BILL TO: / SHIP TO: labels in bold (Sales Invoice and
  Journal Entry formats; asked for on 01 Dec 2026).
- The NEWCOM logo of the Sales Invoice formats 220px wide instead of 300px,
  closer to the title's size (asked for on 01 Dec 2026).

The e-invoice fields print only once the invoice has an e-invoice, and print
nothing for a company without e-invoicing; the bold labels and the logo
size apply to every print. Nothing else in a format changes. Safe to run
again: each piece is added only when it is not there yet.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

LINE_VAT_RE = re.compile(r"\{\{\s*(\(\s*row\.tax_rate or 0\s*\)\s*\|\s*abs|row\.tax_rate or 0)\s*\}\}")
SUPPLIER_TRN_RE = re.compile(r'TRN:\s*\{\{[^}]*"Company"[^}]*\}\}')
BUYER_TRN_RE = re.compile(r"Customer TRN:\s*\{\{[^}]*\}\}")
ITEMS_END_RE = re.compile(r"</tfoot>\s*</table>")
PARTY_LABEL_RE = re.compile(r"<p>\s*(BILL FROM|BILL TO|SHIP TO)\s*:\s*</p>")
LOGO_RE = re.compile(
	r'(<img alt="LH" src="/files/NEWCOME_2020_Logo_NEWCOM_04\.png" )'
	r'style="width: (?:300\.0|180)px;" width="(?:300\.0|180)"'
)
LOGO = r'\1style="width: 220px;" width="220"'

SUPPLIER_LINES = '{{ einvoice_party_lines(doc, "supplier") }}'
BUYER_LINES = '{{ einvoice_party_lines(doc, "buyer") }}'
SUMMARY = "{{ einvoice_vat_summary_html(doc) }}"


def _insert_after(html, pattern, text):
	match = pattern.search(html)
	if not match:
		return html
	return html[: match.end()] + text + html[match.end() :]


def bold_party_labels(html):
	return PARTY_LABEL_RE.sub(lambda m: f"<p><b>{m.group(1)}:</b></p>", html)


def updated_html(html):
	"""The Sales Invoice format HTML with the e-invoice fields added
	(unchanged when there is nothing to add)."""
	html = bold_party_labels(html)
	html = LOGO_RE.sub(LOGO, html)
	if "einvoice_line_vat" not in html:
		html = LINE_VAT_RE.sub(lambda m: "{{ einvoice_line_vat(doc, row, %s) }}" % m.group(1), html)
	if SUPPLIER_LINES not in html:
		html = _insert_after(html, SUPPLIER_TRN_RE, "\n                    " + SUPPLIER_LINES)
	if BUYER_LINES not in html:
		html = _insert_after(html, BUYER_TRN_RE, "\n                    " + BUYER_LINES)
	if SUMMARY not in html:
		html = _insert_after(html, ITEMS_END_RE, "\n" + SUMMARY)
	return html


def execute(dry_run=False):
	changed = []
	for row in candidates():
		html = frappe.db.get_value("Print Format", row.name, "html") or ""
		new_html = updated_html(html) if row.doc_type == "Sales Invoice" else bold_party_labels(html)
		if new_html == html:
			continue
		changed.append(row.name)
		if not dry_run:
			doc = frappe.get_doc("Print Format", row.name)
			doc.html = new_html
			doc.flags.ignore_permissions = True
			doc.save()
	return changed
