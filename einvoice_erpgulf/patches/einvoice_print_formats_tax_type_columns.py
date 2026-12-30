"""Sales Invoice prints: the items table's VAT(%) column becomes two columns,
Tax Type and Tax Rate (%) (Finance, 30 Dec 2026, after the MoF guideline
sample).

In the items table (the table whose header has VAT(%)):
- the VAT(%) header cell -> "Tax Type" and "Tax Rate (%)" header cells;
- the cell {{ einvoice_line_vat(doc, row, X) }} -> {{ einvoice_line_tax_type(doc, row) }}
  and {{ einvoice_line_tax_rate(doc, row, X) }} (X, the format's own rate, is kept);
- the footer labels (colspan 3, over Gross / Net Amount, VAT and VAT Amount)
  span one column more (colspan 4), and einvoice_vat_summary_rows(doc, n, 3)
  gets label columns 4, so the footer stays lined up.

A format whose items table does not have that shape is left as it is. Safe to
run again: a format that already has the Tax Type cell is skipped.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

MARKER = "einvoice_line_tax_type("
VAT_TH_RE = re.compile(r"<th([^>]*)>\s*VAT\s*\(%\)\s*</th>")
VAT_TD_RE = re.compile(
	r"<td([^>]*)>\s*\{\{\s*einvoice_line_vat\(\s*doc\s*,\s*row\s*,\s*(.+?)\)\s*\}\}\s*</td>"
)
LABEL_SPAN_RE = re.compile(r'colspan="3"')
SUMMARY_ROWS_RE = re.compile(r"einvoice_vat_summary_rows\(\s*doc\s*,\s*(\d+)\s*,\s*3\s*\)")

TH = (
	'<th style="width: 70px;" class="text-center">Tax Type</th>\n'
	'            <th style="width: 45px;" class="text-center">Tax Rate (%)</th>'
)


def updated_html(html):
	"""The Sales Invoice format HTML with the two columns (unchanged when it
	already has them or its items table is not recognised)."""
	if MARKER in html:
		return html
	th = VAT_TH_RE.search(html)
	if not th:
		return html
	start = html.rfind("<table", 0, th.start())
	end = html.find("</table>", th.end())
	if start < 0 or end < 0:
		return html
	table = html[start:end]
	if len(VAT_TD_RE.findall(table)) != 1:
		return html

	table = VAT_TH_RE.sub(TH, table, count=1)
	table = VAT_TD_RE.sub(
		lambda m: (
			"<td{0}>{{{{ einvoice_line_tax_type(doc, row) }}}}</td>\n"
			"    			<td{0}>{{{{ einvoice_line_tax_rate(doc, row, {1}) }}}}</td>"
		).format(m.group(1), m.group(2).strip()),
		table,
		count=1,
	)
	foot = table.find("<tfoot")
	if foot >= 0:
		tail = LABEL_SPAN_RE.sub('colspan="4"', table[foot:])
		tail = SUMMARY_ROWS_RE.sub(lambda m: "einvoice_vat_summary_rows(doc, %s, 4)" % m.group(1), tail)
		table = table[:foot] + tail
	return html[:start] + table + html[end:]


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
