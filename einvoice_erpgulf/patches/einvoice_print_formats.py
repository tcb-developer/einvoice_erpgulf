"""Add the e-invoice details to the site's own Sales Invoice / Journal Entry
print formats (records made on the site, not shipped by an app).

- The fixed title "{% if doc.is_return %} TAX CREDIT NOTE {% else %} TAX INVOICE {% endif %}"
  becomes {{ einvoice_document_title(doc) }}, which also prints COMMERCIAL
  INVOICE / COMMERCIAL CREDIT NOTE (Finance, 30 Nov 2026).
- The e-invoice lines (UUID, status, type, TINs, Peppol IDs) are added at the
  end of the format's own Invoice No. / Payment Terms tables, so they line up
  with those lines and sit just above BILL FROM. A format without those tables
  gets them as one block above its address section (or its items table).
  They print only once the document has an e-invoice.

Nothing else in a format changes. Both helpers print exactly as before for a
company without e-invoicing. Safe to run again: a format that already has the
block or the new title is left alone.
"""

import re

import frappe

DOCTYPES = ("Sales Invoice", "Journal Entry")
TITLE_RE = re.compile(
	r"\{%-?\s*if\s+doc\.is_return\s*-?%\}\s*TAX CREDIT NOTE\s*"
	r"\{%-?\s*else\s*-?%\}\s*TAX INVOICE\s*\{%-?\s*endif\s*-?%\}"
)
NEW_TITLE = "{{ einvoice_document_title(doc) }}"
ADDRESS_TABLE_RE = re.compile(r'<table[^>]*class="doc-address"')
ITEMS_TABLE = '<table class="table-doc">'
BLOCK = "{{ einvoice_details_html(doc) }}"
INFO_TABLE_RE = re.compile(r'<table[^>]*class="doc-info"[^>]*>')
ROWS_LEFT = '{{ einvoice_details_rows(doc, "left") }}'
ROWS_RIGHT = '{{ einvoice_details_rows(doc, "right") }}'


def _block_position(html):
	match = ADDRESS_TABLE_RE.search(html)
	if match:
		return match.start()
	return html.find(ITEMS_TABLE)


def _info_table_ends(html):
	"""Positions of the closing </tbody> of the first two doc-info tables (the
	Invoice No. column and the Payment Terms column), or None. Those tables
	hold no nested table, so the next </tbody> after each start is its own."""
	ends = []
	for match in INFO_TABLE_RE.finditer(html):
		end = html.find("</tbody>", match.end())
		nested = html.find("<table", match.end())
		if end == -1 or (nested != -1 and nested < end):
			return None
		ends.append(end)
		if len(ends) == 2:
			return ends
	return None


def updated_html(doc_type, html):
	"""The print format HTML with the title and the e-invoice lines added
	(unchanged when there is nothing to add)."""
	if doc_type == "Sales Invoice":
		html = TITLE_RE.sub(NEW_TITLE, html)
	if "einvoice_details_" in html:
		return html
	ends = _info_table_ends(html)
	if ends:
		# right column first, so the left position stays valid
		left, right = ends
		html = html[:right] + ROWS_RIGHT + "\n" + html[right:]
		html = html[:left] + ROWS_LEFT + "\n" + html[left:]
		return html
	position = _block_position(html)
	if position != -1:
		html = html[:position] + BLOCK + "\n    " + html[position:]
	return html


def candidates():
	return frappe.get_all(
		"Print Format",
		filters={
			"doc_type": ["in", DOCTYPES],
			"standard": "No",
			"custom_format": 1,
			"print_format_type": "Jinja",
			# formats shipped by the newcom app (Oman / Bahrain) stay as they are
			"module": ["!=", "Newcom Customizations"],
		},
		fields=["name", "doc_type"],
	)


def execute(dry_run=False):
	changed = []
	for row in candidates():
		html = frappe.db.get_value("Print Format", row.name, "html") or ""
		new_html = updated_html(row.doc_type, html)
		if new_html == html:
			continue
		changed.append(row.name)
		if not dry_run:
			doc = frappe.get_doc("Print Format", row.name)
			doc.html = new_html
			doc.flags.ignore_permissions = True
			doc.save()
	return changed
