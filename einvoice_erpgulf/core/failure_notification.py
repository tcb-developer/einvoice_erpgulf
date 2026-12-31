"""Hourly email of Sales Invoices without an e-invoice (Newcom, 18 Dec 2026).

One combined email goes to the enabled users in E-Invoice Settings > Send To.
It lists every submitted Sales Invoice of an e-invoicing Company that
- was not accepted by the provider (E-Invoice Status "Not Submitted" after at
  least one send attempt), or
- was accepted but then rejected / failed on the network (Reporting Status
  "rejected" or "failed"), or
- is stuck: still "Queued" more than STUCK_AFTER_MINUTES after it was
  submitted. The 5-minute retry job re-queues a Queued invoice after 10
  minutes, so this only happens when the background workers are stopped.
  The submit time is the invoice's modified time (the e-invoice status
  writes do not change it); a later edit only delays the alert.
with the reason. The job runs as hourly_long (long queue) so it still runs
when the default queue, which sends the e-invoices, is stuck. It sends only
between SEND_FROM_HOUR and midnight, system time (Newcom, 26 Dec 2026); the
list is the current state, so the first email of the day also shows what
failed overnight. An invoice keeps appearing every hour until its e-invoice is
created, or until a System Manager excludes it from the Sales Invoice
(E-Invoice > Exclude from Failure Email).
"""

import html
import json
import re
from email.utils import formataddr

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, escape_html, fmt_money, formatdate, get_url_to_form, now_datetime

SETTINGS = "E-Invoice Settings"
EXCLUDE_FIELD = "custom_einvoice_exclude_failure_email"
REJECTED_STATUSES = ("rejected", "failed")
STUCK_AFTER_MINUTES = 60
MAX_ROWS = 200
REASON_LENGTH = 300
SENDER_NAME = "Newcom E Invoicing"
# Hours (system time zone, Asia/Dubai) in which the hourly email may go out:
# 9:00 AM up to midnight.
SEND_FROM_HOUR = 9
SEND_UNTIL_HOUR = 24
FAIL_WORDS = ("fail", "reject", "error", "invalid")

NO_REASON = "No reason was recorded. Open the invoice and use E-Invoice > Send Invoice to try again."
REJECTED_NO_REASON = "Rejected on the e-invoicing network. Open the invoice and use E-Invoice > Get Status for details."
BUYER_NOT_REACHED = (
	"The customer's e-invoicing address could not receive this invoice, so the e-invoicing provider "
	"rejected it and withdrew the tax data from the FTA. Ask the customer to enable invoice receiving "
	"with their e-invoicing provider, then use E-Invoice > Fix and Resubmit on this invoice."
)
STUCK_REASON = (
	"Waiting to be sent for more than 1 hour. The background jobs that send e-invoices may be stopped: "
	"ask IT to check the server, then use E-Invoice > Send Invoice."
)


# ---------------------------------------------------------------- invoices
def get_failed_invoices():
	"""Submitted Sales Invoices without an e-invoice, oldest first."""
	companies = frappe.get_all("Company", filters={"custom_einvoice_enabled": 1}, pluck="name")
	if not companies:
		return []
	exclude_condition = (
		f"and ifnull(`{EXCLUDE_FIELD}`, 0) = 0" if frappe.db.has_column("Sales Invoice", EXCLUDE_FIELD) else ""
	)
	rows = frappe.db.sql(
		f"""
		select name, company, customer, customer_name, posting_date, grand_total, currency, is_return, custom_document_id,
			custom_einvoice_status, custom_reporting_status, custom_einvoice_send_attempts,
			custom_einvoice_next_retry, custom_submit_response, custom_document_status_response,
			modified
		from `tabSales Invoice`
		where docstatus = 1
			and company in %(companies)s
			{exclude_condition}
			and (
				(custom_einvoice_status = 'Not Submitted' and ifnull(custom_einvoice_send_attempts, 0) > 0)
				or lower(ifnull(custom_reporting_status, '')) in %(rejected)s
				or (custom_einvoice_status = 'Queued' and modified < %(stuck_before)s)
			)
		order by posting_date, name
		""",
		{
			"companies": companies,
			"rejected": REJECTED_STATUSES,
			"stuck_before": add_to_date(now_datetime(), minutes=-STUCK_AFTER_MINUTES),
		},
		as_dict=True,
	)
	# B2C customers get no e-invoice: an unsent one is not a failure.
	from einvoice_erpgulf.core.submit_sales import _has_document_id
	from einvoice_erpgulf.core.validation import b2c_customers

	b2c = set(b2c_customers())
	rows = [r for r in rows if not (r.customer in b2c and not _has_document_id(r.custom_document_id))]
	for row in rows:
		row.rejected = (row.custom_reporting_status or "").lower() in REJECTED_STATUSES
		row.stuck = not row.rejected and row.custom_einvoice_status == "Queued"
		if row.rejected:
			row.reason = rejection_reason(row.custom_document_status_response)
		elif row.stuck:
			row.reason = STUCK_REASON
		else:
			row.reason = submit_failure_reason(row.custom_submit_response, invoice_item_codes(row.name))
	return rows


# ---------------------------------------------------------------- reasons
# Older Newcom "customer details missing" text (before 21 Dec 2026): a long
# explanation followed by "<br>&bull; Field: hint" items. Stored responses keep
# it until the invoice is sent again, so it is read back as the short form.
OLD_CUSTOMER_MESSAGE = re.compile(
	r"^Customer (?P<customer>.+?) has Peppol ID .*?send the e-invoice again:(?P<items>.*)$", re.S
)


CUSTOMER_FIELDS_HEAD = "Customer {0} data missing in these fields"


def _plain_text(text):
	"""Tags and HTML entities out, one space between words. A line break or a
	bullet starts a new line ("\n"): a reason may span lines, e.g.
	"Customer X data missing in these fields" then "Peppol ID, ...". The
	invoice banner, the send pop-up and the email show them as lines."""
	text = re.sub(r"<\s*(br|/li|/p|/div)\s*/?>", "\n", str(text or ""), flags=re.I)
	text = html.unescape(re.sub(r"<[^>]+>", " ", text))
	parts = [re.sub(r"\s+", " ", part).strip(" \t;\u2022*-") for part in re.split(r"[\n\u2022]", text)]
	return "\n".join(part for part in parts if part)


def one_line(text):
	"""A reason on one line (report cells): two lines join with ": ", more with "; "."""
	lines = [line for line in str(text or "").split("\n") if line.strip()]
	return ": ".join(lines) if len(lines) == 2 else "; ".join(lines)


def _short_customer_message(text):
	match = OLD_CUSTOMER_MESSAGE.match(text)
	if not match:
		return text
	fields = []
	for item in re.split(r"<br\s*/?>|&bull;|\u2022|\n", match.group("items")):
		item = _plain_text(item)
		if not item or item.lower().startswith(("this is a commercial", "a commercial")):
			continue
		name = item.split(":")[0].split(" (")[0].strip()
		if name.startswith("Legal Registration Identifier Type"):
			name = _("Legal Registration Identifier Type (must be Commercial/Trade license or empty)")
		fields.append(name)
	fields = list(dict.fromkeys(fields))
	if not fields:
		return text
	return _(CUSTOMER_FIELDS_HEAD).format(match.group("customer").strip()) + "\n" + ", ".join(fields)


def _clean(text):
	text = _plain_text(_short_customer_message(str(text or "")))
	if len(text) > REASON_LENGTH:
		text = text[: REASON_LENGTH - 3].rstrip() + "..."
	return text


def _field_label(key):
	return str(key).replace("_", " ").strip().capitalize()


def _messages(value, key=None, items=None):
	"""Flatten a provider error body ({"errors": {...}}, lists, "message") into
	short lines; field paths and rules in plain words (core/error_text.py)."""
	from einvoice_erpgulf.core.error_text import humanize_error, is_field_path

	if isinstance(value, dict):
		lines = []
		for k, v in value.items():
			if k in ("status", "status_code", "code", "success", "timestamp", "path", "trace", "uuid"):
				continue
			child_key = None if k in ("errors", "error", "message", "detail", "details", "title", "msg") else k
			lines.extend(_messages(v, child_key, items))
		return lines
	if isinstance(value, list):
		lines = []
		for v in value:
			lines.extend(_messages(v, key, items))
		return lines
	if value in (None, "", True, False):
		return []
	text = _clean(value)
	if key and is_field_path(key):
		return [humanize_error(key, text, items)]
	return [humanize_error(None, text) if not key else f"{_field_label(key)}: {text}"]


def reason_lines(response_text, items=None):
	"""Readable reasons from a stored provider response, one per line."""
	text = (response_text or "").strip()
	if not text:
		return []
	try:
		body = json.loads(text)
	except (ValueError, TypeError):
		return [_clean(text)]
	lines = list(dict.fromkeys(_messages(body, items=items)))  # keep order, drop repeats
	return lines or [_clean(text)]


def invoice_item_codes(name):
	return frappe.get_all(
		"Sales Invoice Item", filters={"parent": name, "parenttype": "Sales Invoice"},
		pluck="item_code", order_by="idx asc",
	)


def submit_failure_reason(response_text, items=None):
	"""Readable reason from the stored provider response (JSON or plain text)."""
	lines = reason_lines(response_text, items)
	if not lines:
		return NO_REASON
	return _clean("; ".join(lines))


def rejection_reason(status_response):
	"""Message of the last failure event in the stored status log, if any."""
	try:
		events = json.loads(status_response or "null")
	except (ValueError, TypeError):
		events = None
	if isinstance(events, list):
		# Marmin: delivery to the buyer (C3) failed; the tax data is then
		# withdrawn from the FTA (INV-2026-13357, 22 Dec 2026).
		for event in events:
			if not isinstance(event, dict):
				continue
			words = f"{event.get('event') or ''} {event.get('message') or ''}".lower()
			if "c3" in words and any(w in words for w in ("fail", "error")):
				return BUYER_NOT_REACHED
		for event in reversed(events):
			if not isinstance(event, dict):
				continue
			words = f"{event.get('event') or ''} {event.get('message') or ''}".lower()
			if any(w in words for w in FAIL_WORDS):
				return _clean(event.get("message") or _field_label(event.get("event")))
	return REJECTED_NO_REASON


FORM_NO_REASON = (
	"The e-invoicing network did not send a reason. Use Get Document Status to fetch the latest details."
)


@frappe.whitelist()
def get_failure_reason(name):
	"""Reason shown on a Sales Invoice whose reporting failed or was rejected,
	or whose e-invoice the provider did not accept, else None: a list of
	reasons, one of which may hold line breaks."""
	frappe.has_permission("Sales Invoice", "read", name, throw=True)
	row = frappe.db.get_value(
		"Sales Invoice", name,
		["custom_reporting_status", "custom_document_status_response", "custom_einvoice_status",
		 "custom_einvoice_send_attempts", "custom_submit_response"],
		as_dict=True,
	)
	if not row:
		return None
	if (row.custom_reporting_status or "").lower() in REJECTED_STATUSES:
		reason = rejection_reason(row.custom_document_status_response)
		return [FORM_NO_REASON if reason == REJECTED_NO_REASON else reason]
	if row.custom_einvoice_status == "Not Submitted" and cint(row.custom_einvoice_send_attempts) > 0:
		return reason_lines(row.custom_submit_response, invoice_item_codes(name)) or [NO_REASON]
	return None


# ---------------------------------------------------------------- email
def get_recipients():
	settings = frappe.get_single(SETTINGS)
	if not cint(settings.send_failure_email):
		return []
	emails = []
	for row in settings.failure_email_users or []:
		if not cint(row.enabled):
			continue
		if row.user:
			# A disabled user gets nothing; the user's current email wins.
			user = frappe.db.get_value("User", row.user, ["enabled", "email"], as_dict=True)
			if not user or not cint(user.enabled):
				continue
			email = user.email or row.email
		else:
			email = row.email  # typed email, no user
		email = (email or "").strip()
		if email and email.lower() not in [e.lower() for e in emails]:
			emails.append(email)
	return emails


def _cell(value, extra=""):
	return f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;vertical-align:top;{extra}">{value}</td>'


def build_email(rows):
	stuck = sum(1 for r in rows if r.stuck)
	rejected = sum(1 for r in rows if r.rejected)
	not_sent = len(rows) - stuck - rejected
	shown = rows[:MAX_ROWS]

	head = "".join(
		f'<th style="padding:6px 8px;text-align:left;background:#f3f4f6;border-bottom:1px solid #d1d5db;">{h}</th>'
		for h in (_("Invoice"), _("Customer"), _("Date"), _("Amount"), _("Problem"), _("Reason"))
	)
	body = []
	for r in shown:
		kind = _("Credit Note") if cint(r.is_return) else _("Invoice")
		link = f'<a href="{get_url_to_form("Sales Invoice", r.name)}">{escape_html(r.name)}</a><br><span style="color:#6b7280;">{kind}</span>'
		if r.stuck:
			problem = f'<span style="color:#7c3aed;font-weight:600;">{_("Stuck in queue")}</span>'
			problem += f'<br><span style="color:#6b7280;">{_("since {0}").format(frappe.utils.format_datetime(r.modified, "dd-MM-yyyy HH:mm"))}</span>'
		elif r.rejected:
			problem = f'<span style="color:#b91c1c;font-weight:600;">{_("Rejected / failed")}</span>'
		else:
			problem = f'<span style="color:#b45309;font-weight:600;">{_("Not sent")}</span>'
			problem += f'<br><span style="color:#6b7280;">{_("{0} attempt(s)").format(cint(r.custom_einvoice_send_attempts))}'
			if r.custom_einvoice_next_retry:
				problem += "<br>" + _("retrying automatically")
			problem += "</span>"
		body.append(
			"<tr>"
			+ _cell(link, "white-space:nowrap;")
			+ _cell(escape_html(r.customer_name or r.customer or ""))
			+ _cell(formatdate(r.posting_date), "white-space:nowrap;")
			+ _cell(fmt_money(r.grand_total, currency=r.currency), "white-space:nowrap;text-align:right;")
			+ _cell(problem, "white-space:nowrap;")
			+ _cell(escape_html(r.reason).replace("\n", "<br>"))
			+ "</tr>"
		)

	more = ""
	if len(rows) > len(shown):
		more = "<p>" + _("{0} more invoices are not shown. See the E-Invoice Sales Status Report.").format(
			len(rows) - len(shown)
		) + "</p>"

	summary = _("{0} submitted Sales Invoice(s) do not have an e-invoice yet: {1} not sent, {2} rejected or failed on the network.").format(
		len(rows), not_sent, rejected
	)
	if stuck:
		summary += " " + _("{0} are stuck waiting to be sent: please ask IT to check the server's background jobs.").format(stuck)
	message = f"""
<div style="font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#111827;">
	<p>{summary}</p>
	<p>{_("Please fix the reason, then open the invoice and use E-Invoice &gt; Send Invoice.")}</p>
	<table style="border-collapse:collapse;width:100%;font-size:12px;">
		<thead><tr>{head}</tr></thead>
		<tbody>{''.join(body)}</tbody>
	</table>
	{more}
</div>"""
	subject = _("E-Invoice: {0} Sales Invoice(s) need attention").format(len(rows))
	return subject, message


def email_sender(rows=None):
	"""'<E-Invoice Settings > Sender Name, default Newcom E Invoicing>
	<outgoing address>' instead of the outgoing Email
	Account's own name (e.g. "No-reply"), so users take the email seriously
	(Newcom, 21 Dec 2026). Frappe keeps only letters, digits, spaces and / _ '
	in a sender name, so it cannot read "E-Invoicing". None (Frappe's default
	sender) when there is no outgoing account."""
	from frappe.email.doctype.email_account.email_account import EmailAccount

	account = EmailAccount.find_outgoing(match_by_doctype=SETTINGS)
	if not account or not account.get("email_id"):
		return None
	name = (frappe.db.get_single_value(SETTINGS, "failure_email_sender_name") or "").strip() or SENDER_NAME
	return formataddr((name, account.email_id))


def in_sending_hours(now=None):
	"""True from SEND_FROM_HOUR:00 up to midnight, system time."""
	return SEND_FROM_HOUR <= (now or now_datetime()).hour < SEND_UNTIL_HOUR


def send_failed_einvoice_email():
	"""Scheduled hourly (hooks.py). Queues one email; nothing when there is
	nothing to report, nobody to tell, or it is outside the sending hours."""
	if not in_sending_hours():
		return None
	if not frappe.db.exists("DocType", SETTINGS):
		return None
	recipients = get_recipients()
	if not recipients:
		return None
	rows = get_failed_invoices()
	if not rows:
		return None
	subject, message = build_email(rows)
	frappe.sendmail(
		recipients=recipients,
		sender=email_sender(rows),
		subject=subject,
		message=message,
		reference_doctype=SETTINGS,
		reference_name=SETTINGS,
		# Every recipient in "To" on each copy, so all of them see who else
		# got the list and Reply all reaches the whole group. Frappe's
		# default shows only the receiving address (Newcom, 22 Dec 2026).
		expose_recipients="header",
	)
	return {"recipients": recipients, "invoices": len(rows), "sent_at": now_datetime()}


# ---------------------------------------------------------------- exclude button
@frappe.whitelist(methods=["POST"])
def set_failure_email_exclusion(invoice_name, exclude):
	"""Sales Invoice button: stop (or restart) listing this invoice in the
	hourly email. System Manager only (Administrator has every role)."""
	frappe.only_for("System Manager")
	exclude = 1 if cint(exclude) else 0
	doc = frappe.get_doc("Sales Invoice", invoice_name)
	doc.check_permission("read")
	if doc.docstatus != 1:
		frappe.throw(_("Only a submitted Sales Invoice can be changed here."))
	if cint(doc.get(EXCLUDE_FIELD)) == exclude:
		return exclude
	doc.db_set(EXCLUDE_FIELD, exclude, update_modified=False)
	doc.add_comment(
		"Info",
		_("Excluded from the hourly failed e-invoice email") if exclude
		else _("Included again in the hourly failed e-invoice email"),
	)
	return exclude
