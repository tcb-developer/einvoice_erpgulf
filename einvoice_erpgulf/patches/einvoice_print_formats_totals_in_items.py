"""On a print with an e-invoice, the e-invoice totals replace the format's own
totals rows in the items table (Finance, 01 Dec 2026).

The site's own Sales Invoice formats (after einvoice_print_formats_summary_in_items)
end their items table with Total / Discount / VAT / Round Off / Grand Total rows,
then the VAT breakdown with a separate "E-Invoice Totals" block. Now:

- with an e-invoice: the Total in Words cell stays, and beside it the e-invoice
  totals (Items Net Total ... Total Including VAT, no heading) take the place
  of the format's totals rows; the VAT breakdown follows on its own.
- without an e-invoice: the format's own rows print exactly as before.
- an e-invoice sent with Payment Means Code 30 - Credit transfer prints the
  company's bank details beside the VAT breakdown, except in formats that
  already print their own bank block (they contain "IBAN").

The format's first totals row is read as
<tr><td colspan=L rowspan=R ...>words</td><td colspan=M class="text-right">label</td><td>amount</td></tr>.
A format laid out differently, or one that prints its totals converted to
another currency (the USD formats), is left as it is. Safe to run again.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

MARKER = "einvoice_totals(doc)"
SUMMARY_CALL_RE = re.compile(r"\{\{\s*einvoice_vat_summary_rows\(doc,\s*(\d+),\s*(\d+)\)\s*\}\}")
FIRST_ROW_RE = re.compile(
	r'(?P<open><tr>\s*<td colspan="(?P<left>\d+)" rowspan=")(?P<rowspan>[^"]*)(?P<words>"[^>]*>(?:(?!</td>|<table).)*</td>)'
	r'(?P<cells>\s*<td colspan="(?P<label>\d+)" class="text-right">(?:(?!</td>).)*</td>\s*<td[^>]*>(?:(?!</td>).)*?</td>)'
	r"(?P<close>(?:\s*<!--.*?-->)*\s*</tr>)",
	re.S,
)
JINJA_EXPR_RE = re.compile(r"^\{\{\s*(.*?)\s*\}\}$", re.S)

# __LABEL__ / __LEFT__ = the format's column spans, __CELLS__ / __REST__ = its own cells and rows
EINVOICE_FIRST_CELLS = """
            {%- if einv_totals %}
            <td colspan="__LABEL__" class="text-left" style="font-weight: normal;">{{ einv_totals[0].label }}</td>
            <td class="text-right" style="font-weight: normal;">{{ einv_totals[0].amount }}</td>
            {%- else %}__CELLS__
            {%- endif %}"""
EINVOICE_ROWS = """
        {%- if einv_totals %}
        {%- for t in einv_totals[1:] %}
        <tr style="font-weight: {{ 'bold' if t.strong else 'normal' }};">
            <td colspan="__LABEL__" class="text-left">{{ t.label }}</td>
            <td class="text-right">{{ t.amount }}</td>
        </tr>
        {%- endfor %}
        {%- else %}__REST__
        {%- endif %}
        {{ einvoice_vat_breakdown_rows(doc, __LEFT__, __LABEL____BANK__) }}"""


def _rowspan(value):
	"""rowspan attribute: the e-invoice row count, else the format's own value."""
	match = JINJA_EXPR_RE.match(value.strip())
	own = match.group(1) if match else repr(value.strip())
	return "{{ (einv_totals | length) if einv_totals else (%s) }}" % own


def updated_html(html):
	if MARKER in html:
		return html
	call = SUMMARY_CALL_RE.search(html)
	if not call:
		return html
	tfoot = html.rfind("<tfoot", 0, call.start())
	if tfoot == -1:
		return html
	row = FIRST_ROW_RE.search(html, tfoot, call.start())
	if not row:
		return html
	if "currency_conversion_rate" in html[row.start() : call.start()]:
		# USD formats print the totals converted; the e-invoice totals are in
		# the invoice currency, so these keep their own rows.
		return html
	left, label = row.group("left"), row.group("label")
	if (left, label) != call.groups():
		return html  # the summary call and the totals rows disagree: leave it

	first_cells = EINVOICE_FIRST_CELLS.replace("__LABEL__", label).replace("__CELLS__", row.group("cells"))
	first_row = (
		"{%- set einv_totals = einvoice_totals(doc) %}\n        "
		+ row.group("open")
		+ _rowspan(row.group("rowspan"))
		+ row.group("words")
		+ first_cells
		+ row.group("close")
	)
	rest = html[row.end() : call.start()].rstrip()
	# a format that already prints the bank's IBAN keeps its own bank block
	bank = ", 0" if "IBAN" in html else ""
	tail = (
		EINVOICE_ROWS.replace("__BANK__", bank)
		.replace("__LEFT__", left)
		.replace("__LABEL__", label)
		.replace("__REST__", rest)
	)
	return html[: row.start()] + first_row + tail + html[call.end() :]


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
