"""Terms and Conditions under the VAT Category table (Finance, 02 Dec 2026).

After einvoice_print_formats_summary_block the format prints the summary
block (VAT table left, Payment Details right) and then its own Terms and
Conditions below, leaving empty space under the short VAT table. Now the
format's own terms expression is passed to the block, which prints the terms
under the VAT table; the format's own terms section prints only when the
block did not (e.g. nothing to show in the block).

A format whose terms section does not follow the block call in the usual
shape is left as it is. Safe to run again.
"""

import re

import frappe

from einvoice_erpgulf.patches.einvoice_print_formats import candidates

CALL_RE = re.compile(r"\{\{\s*einvoice_summary_block\(doc(?P<bank>,\s*0)?\)\s*\}\}")
TERMS_RE = re.compile(
	r'(?P<div>[ \t]*<div>\s*<h6><strong>Terms and Conditions</strong></h6>\s*'
	r'<div class="terms">\s*\{\{\s*(?P<expr>.*?)\s*\}\}\s*</div>\s*</div>)',
	re.S,
)
MARKER = "einv_block"


def updated_html(html):
	if MARKER in html:
		return html
	call = CALL_RE.search(html)
	if not call:
		return html
	terms = TERMS_RE.search(html, call.end())
	if not terms:
		return html
	bank = call.group("bank") or ""
	new_call = "{%%- set einv_block = einvoice_summary_block(doc%s, terms=(%s)) %%}{{ einv_block }}" % (
		bank,
		terms.group("expr"),
	)
	new_terms = "{%- if 'einv-terms' not in einv_block %}\n" + terms.group("div") + "\n{%- endif %}"
	return (
		html[: call.start()]
		+ new_call
		+ html[call.end() : terms.start()]
		+ new_terms
		+ html[terms.end() :]
	)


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
