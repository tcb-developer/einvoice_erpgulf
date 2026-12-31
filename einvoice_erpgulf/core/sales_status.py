"""E-invoice stage of a Sales Invoice, shared by the E-Invoice Dashboard and the
E-Invoice Sales Register report so a card count and the report it opens always
agree (Newcom, 27 Dec 2026).

Every Sales Invoice has exactly one stage. Status groups (the dashboard cards)
are sets of stages, plus "Success From ASP" (accepted by the provider, whatever
the FTA said later) and "Needs Attention" (a problem someone has to act on).
"""

import frappe
from frappe import _
from frappe.utils import cint, getdate

REPORTED = "Reported"
WAITING = "Waiting for FTA"
REJECTED = "Rejected"
FAILED = "Failed"
QUEUED = "Queued"
NOT_SUBMITTED = "Not Submitted"
CANCELLED = "Cancelled"
DRAFT = "Draft"

# Order used in charts and the report's stage filter.
STAGES = (REPORTED, WAITING, REJECTED, FAILED, QUEUED, NOT_SUBMITTED, CANCELLED, DRAFT)
SUBMITTED_STAGES = (REPORTED, WAITING, REJECTED, FAILED, QUEUED, NOT_SUBMITTED)

# Status group -> label. The keys are the report's "Status" filter values and
# the dashboard card keys.
GROUPS = {
	"submitted": "All Submitted",
	"reported": "Reported",
	"success": "Success From ASP",
	"waiting": "Waiting for FTA",
	"rejected": "Rejected",
	"failed": "Failed",
	"queued": "Queued",
	"not_submitted": "Not Submitted",
	"needs_attention": "Needs Attention",
	"cancelled": "Cancelled",
	"draft": "Draft",
}

GROUP_STAGES = {
	"submitted": set(SUBMITTED_STAGES),
	"reported": {REPORTED},
	"waiting": {WAITING},
	"rejected": {REJECTED},
	"failed": {FAILED},
	"queued": {QUEUED},
	"not_submitted": {NOT_SUBMITTED},
	"cancelled": {CANCELLED},
	"draft": {DRAFT},
}

REPORTING_LABELS = {
	"reported": "Reported",
	"pending": "Waiting for FTA",
	"rejected": "Rejected",
	"failed": "Failed",
}


def stage_of(docstatus, einvoice_status, reporting_status):
	"""The one stage of an invoice from its document status, provider status
	and FTA reporting status."""
	docstatus = cint(docstatus)
	if docstatus == 2:
		return CANCELLED
	if docstatus == 0:
		return DRAFT
	reporting = (reporting_status or "").strip().lower()
	einvoice = (einvoice_status or "").strip()
	if reporting == "reported":
		return REPORTED
	if reporting == "rejected" or einvoice == "Rejected":
		return REJECTED
	if reporting == "failed":
		return FAILED
	if einvoice == "Success":
		return WAITING
	if einvoice == "Queued":
		return QUEUED
	return NOT_SUBMITTED


def needs_attention(stage, send_attempts=0):
	"""Rejected, failed, queued for a retry, or tried and not accepted."""
	return stage in (REJECTED, FAILED, QUEUED) or (stage == NOT_SUBMITTED and cint(send_attempts) > 0)


def in_group(group, stage, einvoice_status=None, send_attempts=0):
	"""Whether an invoice of this stage belongs to a status group. An empty or
	unknown group means every invoice."""
	if not group or group not in GROUPS:
		return True
	if group == "success":
		return stage in SUBMITTED_STAGES and (einvoice_status or "").strip() == "Success"
	if group == "needs_attention":
		return needs_attention(stage, send_attempts)
	return stage in GROUP_STAGES[group]


def docstatus_filter(group):
	"""Document status a group is limited to, so the query reads fewer rows."""
	if group == "cancelled":
		return 2
	if group == "draft":
		return 0
	if group in GROUPS:
		return 1
	return None


def reporting_label(reporting_status):
	value = (reporting_status or "").strip().lower()
	return _(REPORTING_LABELS.get(value, "Not Reported" if not value else value.title()))


def group_query_filters(group):
	"""Database filters that narrow a status group before stage_of() decides,
	so the report and dashboard do not read every invoice of the period.
	Returns (filters, or_filters); both are supersets of the group."""
	sent_reporting = SENT_REPORTING_STATUSES
	if group == "reported":
		return [["custom_reporting_status", "=", "reported"]], None
	if group in ("success", "waiting"):
		filters = [["custom_einvoice_status", "=", "Success"]]
		if group == "waiting":
			filters.append(["custom_reporting_status", "not in", sent_reporting])
		return filters, None
	if group == "rejected":
		return [], [["custom_einvoice_status", "=", "Rejected"], ["custom_reporting_status", "=", "rejected"]]
	if group == "failed":
		return [["custom_reporting_status", "=", "failed"]], None
	if group == "queued":
		return [["custom_einvoice_status", "=", "Queued"]], None
	if group == "not_submitted":
		return [
			["custom_einvoice_status", "not in", ["Success", "Rejected", "Queued"]],
			["custom_reporting_status", "not in", sent_reporting],
		], None
	if group == "needs_attention":
		return [], ATTENTION_OR_FILTERS
	return [], None


# E-Invoice Starting Date rule (dashboard and the reports it opens): invoices
# dated on or after the starting date, plus older invoices that went to
# e-invoicing anyway (accepted, rejected, queued, any reporting result, or at
# least one send attempt), so an old invoice sent today is still counted.
SENT_EINVOICE_STATUSES = ["Success", "Rejected", "Queued"]
SENT_REPORTING_STATUSES = ["reported", "rejected", "failed"]
SENT_OR_FILTERS = [
	["custom_einvoice_status", "in", SENT_EINVOICE_STATUSES],
	["custom_reporting_status", "in", SENT_REPORTING_STATUSES],
	["custom_einvoice_send_attempts", ">", 0],
]
# Every invoice in these groups went to e-invoicing, so the rule keeps them all.
SENT_GROUPS = {"reported", "success", "waiting", "rejected", "failed", "queued", "needs_attention"}


def einvoice_start_date():
	"""E-Invoice Starting Date from E-Invoice Settings, or None."""
	if not frappe.get_meta("E-Invoice Settings").has_field("einvoice_start_date"):
		return None
	# Raw value: an empty Date can read back as 0001-01-01 through get_single_value.
	row = frappe.db.sql(
		"select value from `tabSingles` where doctype = %s and field = %s",
		("E-Invoice Settings", "einvoice_start_date"),
	)
	value = row[0][0] if row else None
	return getdate(value) if value else None


def start_date_filters(group, start, only_attention=False):
	"""(filters, or_filters) applying the E-Invoice Starting Date rule to a
	query for a status group. Empty when there is no starting date or every
	invoice of the group went to e-invoicing."""
	if not start or group in SENT_GROUPS or only_attention:
		return [], None
	if group == "not_submitted":
		# Not Submitted invoices went to e-invoicing only if a send was tried.
		return [], [["posting_date", ">=", start], ["custom_einvoice_send_attempts", ">", 0]]
	return [], [["posting_date", ">=", start]] + SENT_OR_FILTERS


# Superset of "needs attention": rejected, failed, queued, or tried at least once.
ATTENTION_OR_FILTERS = [
	["custom_einvoice_status", "in", ["Rejected", "Queued"]],
	["custom_reporting_status", "in", ["rejected", "failed"]],
	["custom_einvoice_send_attempts", ">", 0],
]


def attention_reason(stage, einvoice_status, submit_response, status_response):
	"""Reason an invoice needs attention, read the same way as the invoice form
	and the failure email (core/failure_notification.py)."""
	from einvoice_erpgulf.core.failure_notification import (
		FORM_NO_REASON,
		NO_REASON,
		REJECTED_NO_REASON,
		rejection_reason,
		submit_failure_reason,
	)

	if stage in (REJECTED, FAILED) and (einvoice_status or "").strip() != "Rejected":
		# Accepted by the provider, then rejected or failed later: the reason
		# is in the status log.
		reason = rejection_reason(status_response)
		return FORM_NO_REASON if reason == REJECTED_NO_REASON else reason
	if submit_response:
		return submit_failure_reason(submit_response)
	if stage == QUEUED:
		return _("Waiting for the next automatic retry.")
	return NO_REASON


# Reason labels for the "Top Failure Reasons" panels: a short label, one line
# saying what to check, and whose IDs the panel lists for it (CUSTOMER when the
# fix is on the customer record, INVOICE when it is on the invoice). Checked in
# order against the full reason; the first match wins.
CUSTOMER = "customer"
INVOICE = "invoice"
SHORT_REASONS = (
	(
		("could not receive this invoice",),
		"Customer cannot receive e-invoices",
		"Their e-invoicing inbox is not active. Ask them to enable it, then use E-Invoice > Fix and Resubmit.",
		CUSTOMER,
	),
	(
		("did not send a reason", "rejected on the e-invoicing network"),
		"Rejected by the network, no reason given",
		"Open the invoice and use Get Document Status to fetch the details.",
		INVOICE,
	),
	(
		("no reason was recorded",),
		"Not accepted, no reason recorded",
		"Open the invoice and use E-Invoice > Send Invoice to try again.",
		INVOICE,
	),
	(
		("next automatic retry", "waiting to be sent"),
		"Waiting for the next automatic retry",
		"Sent again on its own. If it waits over an hour, ask IT to check the server.",
		INVOICE,
	),
	(
		("not registered on the e-invoicing network", "not onboarded"),
		"Customer Peppol ID not registered",
		"The ID is not on the e-invoicing network. Check it with the customer.",
		CUSTOMER,
	),
	(
		("already has an e-invoice", "already exists"),
		"Invoice number already sent before",
		"This number already has an e-invoice. Check for a duplicate invoice.",
		INVOICE,
	),
	(
		("commercial invoice", "commercial credit note"),
		"Wrong VAT Category for a Commercial invoice",
		"Fix the VAT Category on the items, then send again.",
		INVOICE,
	),
	(
		("beneficiary",),
		"Free Zone Beneficiary ID missing",
		"Add the Beneficiary ID on the customer, then send again.",
		CUSTOMER,
	),
	(
		("transaction type",),
		"Transaction Type details missing",
		"Fill the Transaction Type fields on the invoice, then send again.",
		INVOICE,
	),
	(
		("peppol",),
		"Problem with the customer Peppol ID",
		"Check the Peppol ID on the customer record.",
		CUSTOMER,
	),
	(
		("trade licence", "trade license", "legal registration"),
		"Customer trade licence missing",
		"Add the trade licence number on the customer, then send again.",
		CUSTOMER,
	),
	(
		(" trn", "trn ", "tax id"),
		"Customer TRN missing or wrong",
		"Check the TRN on the customer record with the customer, then send again.",
		CUSTOMER,
	),
	(
		("company address", "company (seller)"),
		"Company (seller) details incomplete",
		"Complete the company address and TRN, then send again.",
		INVOICE,
	),
	(
		("customer address", "address line", "city", "postal code", "emirate", "country"),
		"Customer address incomplete",
		"Complete the customer billing address, then send again.",
		CUSTOMER,
	),
	(
		("iban", "payment means"),
		"Payment details missing",
		"Add the payment method or IBAN, then send again.",
		INVOICE,
	),
	(
		("vat category", "vat rate", "vat exemption"),
		"VAT details wrong on the items",
		"Check the VAT rate and VAT Category on each item.",
		INVOICE,
	),
	(
		("original invoice", "return against", "credit note reason", "credit note type"),
		"Credit note details missing",
		"Set the original invoice and the credit note reason, then send again.",
		INVOICE,
	),
	(
		("timed out", "timeout", "connection", "temporarily", "unavailable", "502", "503", "504"),
		"Provider did not respond in time",
		"A temporary problem. Send the invoice again.",
		INVOICE,
	),
	(
		("uom", "quantity", "rate", "discount", "item"),
		"Item line details wrong",
		"Check the UOM, quantity, rate and discount on the items.",
		INVOICE,
	),
)


def reason_info(reason):
	"""Short label, one-line hint and subject (CUSTOMER / INVOICE) for a full
	reason, for summary panels."""
	text = f" {(reason or '').lower()} "
	for words, label, hint, subject in SHORT_REASONS:
		if any(word in text for word in words):
			return {"label": _(label), "hint": _(hint), "subject": subject}
	first = (reason or "").strip().split(". ")[0].split("; ")[0].rstrip(".")
	if len(first) > 70:
		first = first[:66].rsplit(" ", 1)[0].rstrip(",;:") + "..."
	return {"label": first, "hint": "", "subject": INVOICE}


def short_reason(reason):
	"""The short label alone (see reason_info)."""
	return reason_info(reason)["label"]
