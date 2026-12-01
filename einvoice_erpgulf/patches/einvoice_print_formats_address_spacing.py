"""Even line spacing in the address columns of the site's own Sales Invoice
print formats (asked for on 01 Dec 2026):

- BILL FROM: the company name and its address were two paragraphs, so there
  was a bigger gap between them than between the lines under BILL TO and
  SHIP TO. They become one block of lines, like the other two columns.
- BILL TO: "{{ doc.address_display }} <br>" printed a blank line before
  Customer TRN, because the address already ends with a line break. The
  extra break is now added only when the address does not end with one.

Nothing else changes. Safe to run again.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

COMPANY_PARAGRAPHS_RE = re.compile(r"<p>\s*\{\{\s*doc\.company\s*\}\}\s*</p>(\s*)<p>(.*?)</p>", re.S)
ADDRESS_BREAK_RE = re.compile(r"\{\{\s*doc\.address_display\s*\}\}\s*<br>")
ADDRESS_BREAK = '{{ doc.address_display }}{% if not (doc.address_display or "").strip().endswith("<br>") %}<br>{% endif %}'


def updated_html(html):
	start = html.find("BILL FROM")
	if start != -1:
		match = COMPANY_PARAGRAPHS_RE.search(html, start)
		if match and match.start() < html.find("BILL TO", start):
			html = html[: match.start()] + "{{ doc.company }}<br>" + match.group(1) + match.group(2) + html[match.end() :]
	return ADDRESS_BREAK_RE.sub(lambda m: ADDRESS_BREAK, html)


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
