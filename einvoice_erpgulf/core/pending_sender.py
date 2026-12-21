"""E-Invoice Settings > Send Pending E-Invoices (Newcom, 18 Dec 2026).

One background job sends, one by one, the submitted Sales Invoices that are
- new: still "Queued" (submitted, e-invoice not sent yet, including stuck ones),
- waiting for an automatic retry: "Not Submitted" after a temporary error,
  only for invoices dated on or after Retry Failed E-Invoices From (if set).
Invoices that failed for a data problem (no automatic retry) are not sent
again here: the data must be fixed first (E-Invoice > Send Invoice on the
invoice). Invoices submitted while e-invoicing was off are never touched.

Only one sender runs at a time: it has a fixed job id, and the button refuses
to start it while that job is queued or running.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, format_datetime, now_datetime
from frappe.utils.background_jobs import get_job_status

from einvoice_erpgulf.core.submit_sales import (
	STATUS_NOT_SUBMITTED,
	STATUS_QUEUED,
	_has_document_id,
	retry_failed_from,
	send_einvoice_now,
)

SETTINGS = "E-Invoice Settings"
SENDER_JOB_ID = "einvoice_pending_sender"
SENDER_METHOD = "einvoice_erpgulf.core.pending_sender.send_pending_einvoices"
SENDER_QUEUE = "long"
SENDER_TIMEOUT = 3600
SENDER_BATCH = 500
STATE_KEY = "einvoice_pending_sender_state"

SENT_RESULTS = ("sent", "already_sent", "already_at_provider")


def get_pending_invoices(limit=SENDER_BATCH):
	companies = frappe.get_all("Company", filters={"custom_einvoice_enabled": 1}, pluck="name")
	if not companies:
		return []
	rows = frappe.db.sql(
		"""
		select name, custom_einvoice_status, custom_document_id
		from `tabSales Invoice`
		where docstatus = 1
			and company in %(companies)s
			and (
				custom_einvoice_status = %(queued)s
				or (
					custom_einvoice_status = %(not_submitted)s and custom_einvoice_next_retry is not null
					and (%(retry_from)s is null or posting_date >= %(retry_from)s)
				)
			)
		order by posting_date, name
		limit %(limit)s
		""",
		{
			"companies": companies,
			"queued": STATUS_QUEUED,
			"not_submitted": STATUS_NOT_SUBMITTED,
			"retry_from": retry_failed_from(),
			"limit": limit,
		},
		as_dict=True,
	)
	return [r for r in rows if not _has_document_id(r.custom_document_id)]


# Plain Redis get/set on purpose: frappe.cache.get_value keeps a per-process
# copy that set_value(expires_in_sec=...) does not refresh, so a long job
# would keep reading its first value.
def _state_key():
	return frappe.cache.make_key(STATE_KEY)


def _state():
	raw = frappe.cache.get(_state_key())
	try:
		return json.loads(raw) if raw else {}
	except (ValueError, TypeError):
		return {}


def _set_state(**values):
	state = _state()
	state.update(values)
	frappe.cache.set(_state_key(), json.dumps(state, default=str), ex=SENDER_TIMEOUT + 600)


def _clear_state():
	frappe.cache.delete(_state_key())


def _when(value):
	return format_datetime(value, "dd-MM-yyyy HH:mm") if value else _("unknown time")


@frappe.whitelist(methods=["POST"])
def start_pending_einvoice_sender():
	"""Button on E-Invoice Settings. Returns {status, message, indicator}."""
	frappe.only_for("System Manager")
	state = _state()

	status = get_job_status(SENDER_JOB_ID)
	status = getattr(status, "value", status)
	if status == "started":
		return {
			"status": "running",
			"indicator": "orange",
			"message": _(
				"The e-invoice sender is already running. It was started at {0} by {1} for {2} "
				"Sales Invoice(s) and has finished {3} so far. It was not started again: wait "
				"for it to finish, the result will show under Last Run."
			).format(_when(state.get("queued_at")), state.get("user") or _("unknown"),
				cint(state.get("total")), cint(state.get("done"))),
		}
	if status == "queued":
		return {
			"status": "queued",
			"indicator": "orange",
			"message": _(
				"The e-invoice sender is already queued since {0} and is waiting for a background "
				"worker. It was not started again. If it keeps waiting, the server's background "
				"workers are stopped: ask IT to check them."
			).format(_when(state.get("queued_at"))),
		}

	pending = get_pending_invoices()
	if not pending:
		return {
			"status": "nothing",
			"indicator": "blue",
			"message": _("There are no new or stuck Sales Invoices to send."),
		}

	job = frappe.enqueue(
		SENDER_METHOD,
		queue=SENDER_QUEUE,
		timeout=SENDER_TIMEOUT,
		job_id=SENDER_JOB_ID,
		deduplicate=True,
	)
	if not job:  # another user started it a moment ago
		return {
			"status": "running",
			"indicator": "orange",
			"message": _("The e-invoice sender was just started by someone else. It was not started again."),
		}

	new = sum(1 for r in pending if r.custom_einvoice_status == STATUS_QUEUED)
	_clear_state()
	_set_state(queued_at=now_datetime(), user=frappe.session.user, total=len(pending), done=0)
	return {
		"status": "started",
		"indicator": "green",
		"message": _(
			"The e-invoice sender has started in the background for {0} Sales Invoice(s): {1} new or "
			"stuck, {2} waiting for a retry. The result will show under Last Run on this page."
		).format(len(pending), new, len(pending) - new),
	}


def _write_last_run(values):
	"""Write the Last Run fields without touching the form's modified time.
	If E-Invoice Settings was never saved, this is its first stored value:
	keep the Send Failed E-Invoice Email default (on) with it, or the form
	would then show it off."""
	stored = frappe.db.sql(
		"select 1 from `tabSingles` where doctype = %s and field = 'send_failure_email' limit 1", SETTINGS
	)
	if not stored:
		values = dict(values, send_failure_email=1)
	frappe.db.set_single_value(SETTINGS, values, update_modified=False)


def send_pending_einvoices():
	"""Background job (long queue): send the pending invoices one by one."""
	started = now_datetime()
	_write_last_run({"last_sender_started_on": started, "last_sender_finished_on": None,
		"last_sender_result": _("Running")})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit

	counts = {"sent": 0, "failed": 0, "busy": 0, "skipped": 0}
	pending = get_pending_invoices()
	_set_state(total=len(pending), done=0)
	try:
		for i, row in enumerate(pending, 1):
			try:
				result = (send_einvoice_now(row.name, interactive=False) or {}).get("result")
			except Exception:
				frappe.db.rollback()
				frappe.log_error(frappe.get_traceback(), f"E-Invoice Pending Sender Error - {row.name}")
				result = "failed"
			if result in SENT_RESULTS:
				counts["sent"] += 1
			elif result == "failed":
				counts["failed"] += 1
			elif result == "busy":
				counts["busy"] += 1
			else:
				counts["skipped"] += 1
			_set_state(done=i)
	finally:
		summary = _(
			"{0} Sales Invoice(s) picked: {1} sent, {2} failed (see the hourly failure email), "
			"{3} already being sent, {4} skipped."
		).format(len(pending), counts["sent"], counts["failed"], counts["busy"], counts["skipped"])
		_write_last_run({"last_sender_finished_on": now_datetime(), "last_sender_result": summary})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
	return counts
