"""Fix and Resubmit (Newcom, 31 Dec 2026).

A rejected e-invoice is sent again under the same document number, from the
same submitted Sales Invoice or Credit Note Journal Entry, so the number the
customer already has never changes. Meant for rejections caused by buyer
details: the buyer party is built from the Customer and its Address, so the
user corrects those and resubmits. A wrong invoice (items, amounts) still
needs Cancel and Amend.

Marmin accepts a new POST with the same document number only while its
current document for that number is REJECTED or VALIDATION_FAILED: it then
creates a new document and marks the old one OBSOLETE (sandbox tests 8 and 9,
31 Dec 2026). Webhook events are matched by Document ID, so late events for
the old document no longer touch the invoice.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, escape_html, format_datetime, now_datetime

ROLE = "Accounts Manager"
DOCTYPES = ("Sales Invoice", "Journal Entry")
RESUBMITTABLE = ("REJECTED", "VALIDATION_FAILED")
COUNT_FIELD = "custom_einvoice_resubmit_count"
HISTORY_FIELD = "custom_einvoice_previous_document_ids"


# ------------------------------------------------------------- who and when
def _has_role(user=None):
	return ROLE in frappe.get_roles(user or frappe.session.user)


def _has_document_id(doc):
	from einvoice_erpgulf.core.submit_sales import _has_document_id

	return _has_document_id(doc.get("custom_document_id"))


def _applies(doc):
	from einvoice_erpgulf.core.amend import _applies

	return _applies(doc)


def is_rejected(doc):
	return doc.get("custom_einvoice_status") == "Rejected" or (
		(doc.get("custom_reporting_status") or "").strip().lower() in ("rejected", "failed")
	)


def eligible(doc):
	"""The document may be offered Fix and Resubmit (Marmin is still asked
	before anything is sent)."""
	return (
		doc.doctype in DOCTYPES
		and doc.docstatus == 1
		and doc.meta.has_field(COUNT_FIELD)
		and _applies(doc)
		and not _is_b2c(doc)
		and _has_document_id(doc)
		and is_rejected(doc)
	)


def _is_b2c(doc):
	"""B2C customers get no e-invoice, so nothing is resent for them (a
	Credit Note entry is already left out by journal_entry.applies)."""
	if doc.doctype != "Sales Invoice":
		return False
	from einvoice_erpgulf.core.submit_sales import is_b2c_invoice

	return is_b2c_invoice(doc)


def _get_doc(doctype, name):
	if doctype not in DOCTYPES:
		frappe.throw(_("Fix and Resubmit is only for Sales Invoice and Journal Entry."))
	if not _has_role():
		frappe.throw(
			_("Only users with the {0} role can resubmit an e-invoice.").format(_(ROLE)),
			frappe.PermissionError,
		)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("submit")
	return doc


# ------------------------------------------------------------ dialog data
def _customer_and_address(doc):
	if doc.doctype == "Journal Entry":
		from frappe.contacts.doctype.address.address import get_default_address

		from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import customer_of

		customer = customer_of(doc)
		return customer, get_default_address("Customer", customer) if customer else None
	return doc.customer, doc.customer_address


def _buyer(doc):
	customer, address = _customer_and_address(doc)
	if not customer:
		return {}
	fields = ["customer_name", "tax_id", "custom_peppol_id"]
	if frappe.get_meta("Customer").has_field("custom_tin"):
		fields.append("custom_tin")
	row = frappe.db.get_value("Customer", customer, fields, as_dict=True) or {}
	address_text = ""
	if address:
		parts = frappe.db.get_value(
			"Address", address, ["address_line1", "address_line2", "city", "country"], as_dict=True
		) or {}
		address_text = ", ".join(p for p in (parts.get(k) for k in ("address_line1", "address_line2", "city", "country")) if p)
	return {
		"customer": customer,
		"customer_name": row.get("customer_name") or customer,
		"tax_id": row.get("tax_id") or "",
		"peppol_id": row.get("custom_peppol_id") or "",
		"tin": row.get("custom_tin") or "",
		"address": address,
		"address_text": address_text,
	}


def _problems(doc):
	"""What still stops the e-invoice, as messages (may hold links)."""
	from einvoice_erpgulf.core.precheck import capture

	if doc.doctype == "Sales Invoice":
		from einvoice_erpgulf.core.precheck import einvoice_problems

		return [message for _group, message in einvoice_problems(doc)]

	from einvoice_erpgulf.core.validation import document_customer_problems
	from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import build_credit_note

	credit_note, message = capture(build_credit_note, doc, reraise=True)
	if message:
		return [message]
	result, message = capture(document_customer_problems, credit_note, reraise=True)
	problems = [
		_("{0} {1} needs: {2}").format(_(dt), frappe.utils.get_link_to_form(dt, name), ", ".join(labels))
		for dt, name, labels in (result or (None, []))[1]
	]
	if message:
		problems.append(message)
	return problems


def _reason(doc):
	"""Same reason the invoice form shows for a rejected e-invoice: the last
	failure in the stored status log (failure_notification.get_failure_reason)."""
	from einvoice_erpgulf.core.failure_notification import FORM_NO_REASON, REJECTED_NO_REASON, rejection_reason

	reason = rejection_reason(doc.get("custom_document_status_response"))
	return FORM_NO_REASON if reason == REJECTED_NO_REASON else reason


def _adapter(doc):
	from einvoice_erpgulf.core.provider_settings import get_active_provider_settings
	from einvoice_erpgulf.core.registry import get_adapter

	settings = get_active_provider_settings(doc.company)
	adapter = get_adapter(settings)
	if not hasattr(adapter, "get_live_state"):
		frappe.throw(_("The e-invoice provider of {0} does not support Fix and Resubmit.").format(doc.company))
	return settings, adapter


@frappe.whitelist(methods=["POST"])
def get_resubmit_info(doctype: str, name: str):
	"""Everything the Fix and Resubmit dialog shows, with the provider's
	current status (read only, nothing is sent)."""
	doc = _get_doc(doctype, name)
	if not eligible(doc):
		frappe.throw(_("This e-invoice is not rejected, so it cannot be resubmitted."), title=_("E-Invoice"))
	return {
		"document_id": doc.custom_document_id,
		"reason": _reason(doc),
		"network": _network_status(doc),
		"buyer": _buyer(doc),
		"problems": _problems(doc),
		"resubmit_count": cint(doc.get(COUNT_FIELD)),
	}


def _network_status(doc):
	"""{overall, participant, fta, resubmittable} from the provider, or
	{"error": text} when it cannot be read."""
	log = frappe.local.message_log
	before = len(log)
	try:
		_settings, adapter = _adapter(doc)
		state = adapter.get_live_state(doc)
	except Exception as e:
		frappe.log_error(frappe.get_traceback(), f"E-Invoice Resubmit Status Error - {doc.name}")
		return {"error": str(e)[:300]}
	finally:
		del log[before:]
	if not state:
		return {"error": _("The e-invoicing provider has no e-invoice for {0}.").format(doc.name)}
	overall = (state.get("overall_status") or "").upper()
	return {
		"overall": overall,
		"participant": state.get("participant_status"),
		"fta": state.get("fta_status"),
		"resubmittable": overall in RESUBMITTABLE,
	}


# --------------------------------------------------------------- resubmit
def _lock(doc):
	if doc.doctype == "Sales Invoice":
		from einvoice_erpgulf.core.submit_sales import _acquire_send_lock, _release_send_lock

		return _acquire_send_lock, _release_send_lock
	from einvoice_erpgulf.countries.ae.providers.marmin import journal_entry as je

	def acquire(name):
		# Same lock as the entry's own send (journal_entry.send_now).
		if je._locked(name):
			return False
		frappe.cache.set_value(je._lock_key(name), 1, expires_in_sec=je.LOCK_TIMEOUT)
		return True

	return acquire, lambda name: frappe.cache.delete_value(je._lock_key(name))


def _set_aside_old_files(doc, old_id):
	"""Keep the rejected document's XML and PDF, renamed, so the new fetch
	does not delete them."""
	short = (old_id or "")[:8]
	for field in ("custom_document_xml", "custom_document_pdf"):
		url = doc.get(field)
		if not url:
			continue
		for name, file_name in frappe.get_all(
			"File",
			filters={"file_url": url, "attached_to_doctype": doc.doctype, "attached_to_name": doc.name},
			fields=["name", "file_name"],
			as_list=True,
		):
			if not (file_name or "").startswith("OBSOLETE"):
				frappe.db.set_value("File", name, "file_name", f"OBSOLETE {short} {file_name}", update_modified=False)
	doc.db_set({"custom_document_xml": None, "custom_document_pdf": None}, update_modified=False)


def _history_line(old_id, overall_status):
	return "{0} | {1} | {2} | {3}".format(
		format_datetime(now_datetime(), "yyyy-MM-dd HH:mm"), old_id, overall_status or "", frappe.session.user
	)


def _record_resubmit(doc, adapter, settings, status_code, response_text, response_data, old_ids, overall_status):
	parsed = adapter.parse_submit_response(status_code, response_data)
	new_id = parsed.get("document_id")
	history = (doc.get(HISTORY_FIELD) or "").strip()
	lines = [history] if history else []
	lines += [_history_line(old_id, overall_status) for old_id in old_ids]
	attempts = cint(doc.get("custom_einvoice_send_attempts")) + 1

	_set_aside_old_files(doc, old_ids[0])
	doc.db_set(
		{
			COUNT_FIELD: cint(doc.get(COUNT_FIELD)) + 1,
			HISTORY_FIELD: "\n".join(lines),
			"custom_document_status_response": None,
		},
		update_modified=False,
	)
	if doc.doctype == "Sales Invoice":
		from einvoice_erpgulf.core.submit_sales import _record_success

		_record_success(
			doc, adapter, settings, attempts, status_code, response_text, new_id,
			parsed.get("reporting_status"), parsed.get("exchange_status"),
		)
	else:
		from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import _record_success

		_record_success(doc, attempts, response_text, new_id, parsed.get("reporting_status"))

	doc.add_comment(
		"Info",
		_("E-invoice resubmitted under the same number {0}. Previous Document ID: {1}. New Document ID: {2}.").format(
			doc.name, ", ".join(old_ids), new_id
		),
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	return new_id


@frappe.whitelist(methods=["POST"])
def resubmit_einvoice(doctype: str, name: str):
	"""Send the rejected e-invoice again with the same document number."""
	doc = _get_doc(doctype, name)
	if not eligible(doc):
		frappe.throw(_("This e-invoice is not rejected, so it cannot be resubmitted."), title=_("E-Invoice"))

	problems = _problems(doc)
	if problems:
		frappe.throw(
			_("Fix these first, then resubmit:") + "<br>" + "<br>".join(problems),
			title=_("E-Invoice details missing"),
		)

	acquire, release = _lock(doc)
	if not acquire(doc.name):
		frappe.throw(_("This e-invoice is being sent right now. Wait a minute, reload and try again."))
	try:
		return _resubmit(doc)
	finally:
		release(doc.name)


def _resubmit(doc):
	from einvoice_erpgulf.core.status_sync import refresh_invoice_status

	settings, adapter = _adapter(doc)
	state = adapter.get_live_state(doc)
	if not state:
		frappe.throw(_("The e-invoicing provider has no e-invoice for {0}, so it cannot be resubmitted.").format(doc.name))
	overall = (state.get("overall_status") or "").upper()
	if overall not in RESUBMITTABLE:
		_safe_refresh(doc, refresh_invoice_status)
		frappe.throw(
			_("The e-invoicing provider shows this e-invoice as {0}, so it cannot be resubmitted.").format(
				overall or _("not final yet")
			),
			title=_("E-Invoice"),
		)

	old_ids = [doc.custom_document_id]
	if state.get("id") and state["id"] != doc.custom_document_id:
		old_ids.append(state["id"])  # sent again outside ERPNext

	if doc.doctype == "Sales Invoice":
		status_code, response_data = adapter.submit_invoice("Sales Invoice", doc)
	else:
		from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import post_credit_note

		adapter, status_code, response_data = post_credit_note(doc)

	response_text = response_data if isinstance(response_data, str) else json.dumps(response_data, default=str)
	if status_code in (200, 201) and adapter.parse_submit_response(status_code, response_data).get("document_id"):
		new_id = _record_resubmit(doc, adapter, settings, status_code, response_text, response_data, old_ids, overall)
		_safe_refresh(doc, refresh_invoice_status)
		return {"result": "resubmitted", "document_id": new_id, "previous": old_ids}

	frappe.log_error(f"HTTP {status_code}\n\n{response_text}", f"E-Invoice Resubmit Not Accepted - {doc.name}")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	if status_code == 409:
		_safe_refresh(doc, refresh_invoice_status)
		frappe.throw(
			_("The e-invoicing provider already has an accepted or pending e-invoice for {0}, so it was not sent again.").format(doc.name),
			title=_("E-Invoice"),
		)
	frappe.throw(
		_("The e-invoicing provider did not accept the resubmitted e-invoice: {0}").format(escape_html(response_text[:1000])),
		title=_("E-Invoice"),
	)


def _safe_refresh(doc, refresh):
	try:
		refresh(doc.doctype, doc.name)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
	except Exception:
		frappe.db.rollback()
		frappe.log_error(frappe.get_traceback(), f"E-Invoice Status Sync Error - {doc.name}")
