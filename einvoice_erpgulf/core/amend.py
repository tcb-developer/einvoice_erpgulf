"""An amended invoice is a new e-invoice (31 Dec 2026, INV-2026-13357-1).

Frappe's Amend copies every field of the cancelled document, "No Copy"
fields included, so the amendment kept the cancelled invoice's Document ID,
statuses and responses. The send then saw a Document ID, said "This invoice
already has an e-invoice ... It is not sent again." and marked it Success.

Before an amended Sales Invoice of a company with e-invoicing on, or an
amended Credit Note Journal Entry that is sent as an e-invoice, is first saved,
its e-invoice result fields go back to their defaults, so it is sent as a new
e-invoice. What the user entered (Transaction Types, VAT codes and so on) is
kept. Other documents and other companies are not touched.
"""

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.utils import cint

RESULT_FIELDS = (
	"custom_document_id",
	"custom_document_xml",
	"custom_document_pdf",
	"custom_einvoice_status",
	"custom_reporting_status",
	"custom_einvoice_status_notification",
	"custom_submit_response",
	"custom_document_status_response",
	"custom_einvoice_send_attempts",
	"custom_einvoice_next_retry",
	"custom_einvoice_exclude_failure_email",
	"custom_einvoice_resubmit_count",
	"custom_einvoice_previous_document_ids",
)
DOCTYPES = ("Sales Invoice", "Journal Entry")


def _defaults(doctype):
	"""{fieldname: default value} of the result fields this doctype has."""
	meta = frappe.get_meta(doctype)
	values = {}
	for fieldname in RESULT_FIELDS:
		df = meta.get_field(fieldname)
		if not df or df.fieldtype in no_value_fields:
			continue
		if df.fieldtype in ("Int", "Check"):
			values[fieldname] = cint(df.default)
		else:
			values[fieldname] = df.default or None
	return values


def _applies(doc):
	"""Sales Invoice of a company with e-invoicing on, or a Credit Note
	Journal Entry sent as an e-invoice."""
	if doc.doctype == "Sales Invoice":
		return bool(doc.company and frappe.db.get_value("Company", doc.company, "custom_einvoice_enabled"))
	if doc.doctype == "Journal Entry":
		from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import applies

		return applies(doc)
	return False


def clear_einvoice_result_on_amend(doc, method=None):
	"""before_insert: an amendment starts with no e-invoice of its own."""
	if doc.get("amended_from") and _applies(doc):
		doc.update(_defaults(doc.doctype))


def repair_amended_documents():
	"""Amendments saved before this fix that still carry the cancelled
	document's Document ID (same scope as above): clear their result fields
	(names returned)."""
	fixed = []
	for doctype in DOCTYPES:
		if not frappe.db.has_column(doctype, "custom_document_id"):
			continue
		table = f"`tab{doctype}`"
		extra = (
			" and a.voucher_type = 'Credit Note' and ifnull(a.is_system_generated, 0) = 0"
			if doctype == "Journal Entry"
			else ""
		)
		names = frappe.db.sql_list(
			f"""select a.name from {table} a
			join {table} b on b.name = a.amended_from
			join `tabCompany` c on c.name = a.company and c.custom_einvoice_enabled = 1
			where a.docstatus < 2 and a.custom_document_id = b.custom_document_id
			and ifnull(a.custom_document_id, '') not in ('', 'Not Submitted'){extra}"""  # nosec - fixed doctype names
		)
		values = _defaults(doctype)
		for name in names:
			old_id = frappe.db.get_value(doctype, name, "custom_document_id")
			frappe.db.set_value(doctype, name, values, update_modified=False)
			frappe.get_doc(doctype, name).add_comment(
				"Info",
				_("E-invoice details copied from the cancelled document (Document ID {0}) were cleared, so this amendment can be sent as a new e-invoice.").format(old_id),
			)
			fixed.append(name)
	return fixed
