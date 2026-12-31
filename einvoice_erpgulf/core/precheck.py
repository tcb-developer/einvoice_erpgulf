"""Sales Invoice submit: can its e-invoice be created?

Runs every basic e-invoice check before the invoice is submitted (company
with e-invoicing switched on only) and lists all the reasons at once in one
pop-up, instead of stopping at the first one. Nothing is sent: the
provider's adapter builds its payload as a dry run (einvoice_problems).

The pop-up has a Force Submit button (public/js/einvoice_force_submit.js):
the invoice is then submitted anyway, the reasons are kept as a comment on
it, and the e-invoice send that follows shows as failed until fixed.

The checks that stopped a submit before this module existed (setup,
customer, Payment Means, Transaction Types) stop every submit, as before.
The extra dry-run checks stop only a submit a user makes from the form or
the list: code that submits invoices itself (e-commerce, scrap, RMA
automation) has no Force Submit, so for it those problems still show only
when the e-invoice is sent, as before.
"""

import json

import frappe
from frappe import _

SETUP = "setup"
CUSTOMER = "customer"
PAYMENT = "payment"
TRANSACTION = "transaction"
SELLER = "seller"
ITEMS = "items"
OTHER = "other"

# Order and wording of the pop-up sections: (title, what to do), translated
# when shown.
GROUPS = {
	SETUP: ("E-invoicing setup", "Ask the person who manages e-invoicing to fix the company's e-invoicing setup."),
	CUSTOMER: ("Customer details", "Open the customer or its address, fill these in and save."),
	PAYMENT: ("Payment Means", "Change the Payment Means on this invoice, or complete the company's bank details."),
	TRANSACTION: ("Transaction Type details", "Fill these in, or remove the Transaction Type if it does not apply. Free Trade Zone and Exports cannot be removed: the system sets them from the invoice's warehouse, Place of Supply, Billing Address and VAT."),
	SELLER: ("Company details", "These are on your own company's record or address."),
	ITEMS: ("Item rows", "Correct these rows on this invoice."),
	OTHER: ("Other e-invoice details", "Correct these on this invoice."),
}

FORCE_FLAG = "einvoice_force_submit"
SETTINGS = "E-Invoice Settings"


def force_submit_roles():
	"""Active roles of E-Invoice Settings > Force Submit Roles."""
	if not frappe.db.exists("DocType", "E-Invoice Force Submit Role"):
		return set()
	return set(
		frappe.get_all(
			"E-Invoice Force Submit Role",
			filters={"parent": SETTINGS, "parenttype": SETTINGS, "parentfield": "force_submit_roles", "is_active": 1},
			pluck="role",
		)
	)


def can_force_submit(user=None):
	"""Force Submit only for users with an active role in E-Invoice Settings
	(Newcom, 21 Dec 2026). No role set: nobody."""
	roles = force_submit_roles()
	return bool(roles) and bool(roles & set(frappe.get_roles(user or frappe.session.user)))

# Submits a user makes from the Sales Invoice form or list.
USER_SUBMIT_METHODS = (
	"frappe.desk.form.save.savedocs",
	"frappe.client.submit",
	"frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
)
USER_SUBMIT_JOBS = ("frappe.desk.doctype.bulk_update.bulk_update._bulk_action",)


def submitted_by_user():
	job = getattr(frappe.local, "job", None)
	if job:
		return (job.get("method") or "") in USER_SUBMIT_JOBS
	if not getattr(frappe.local, "request", None):
		return False
	return (frappe.form_dict.get("cmd") or "") in USER_SUBMIT_METHODS


def _message_text(entry):
	if isinstance(entry, str):
		try:
			entry = json.loads(entry)
		except Exception:
			return entry
	return (entry or {}).get("message") or ""


def capture(fn, *args, log_errors=True, reraise=False, **kwargs):
	"""Run one check. Returns (value, message): message is the text it would
	have shown when it stops the document, else None. Its pop-up is removed,
	so only the combined pop-up is shown. Other errors are raised again for
	the checks that existed before (reraise, as they always stopped the
	submit), else logged and never block the invoice."""
	log = frappe.local.message_log
	before = len(log)
	try:
		return fn(*args, **kwargs), None
	except frappe.ValidationError as e:
		shown = [_message_text(m) for m in log[before:]]
		return None, (shown[-1] if shown and shown[-1] else str(e)) or _("Unknown problem")
	except Exception:
		if reraise:
			raise
		if log_errors:
			frappe.log_error(frappe.get_traceback(), "E-Invoice Submit Pre-check Error")
		return None, None
	finally:
		del log[before:]


def einvoice_problems(doc, dry_run=True):
	"""[(group, message)] that stop this Sales Invoice's e-invoice. Empty when
	it can be created, or when the company has e-invoicing switched off.
	dry_run=False leaves out the provider's dry run (only the checks that
	existed before)."""
	company = frappe.db.get_value(
		"Company", doc.company, ["custom_einvoice_enabled", "custom_einvoice_provider", "country"], as_dict=True
	)
	if not company or not company.custom_einvoice_enabled:
		return []

	from einvoice_erpgulf.core.validation import is_b2c_customer

	if is_b2c_customer(doc.get("customer")):
		return []  # B2C customer: no e-invoice, nothing to check

	from einvoice_erpgulf.core.provider_settings import get_active_provider_settings
	from einvoice_erpgulf.core.registry import assert_provider_registered, get_adapter, get_profile_for_country
	from einvoice_erpgulf.core.validation import document_customer_problems, validate_payment_means

	# Without a working setup nothing else can be checked.
	settings, message = capture(get_active_provider_settings, doc.company, reraise=True)
	if not message:
		_value, message = capture(
			assert_provider_registered, company.custom_einvoice_provider, company=doc.company, reraise=True
		)
	if message:
		return [(SETUP, message)]

	problems = []
	_value, message = capture(get_profile_for_country(company.country).validate_document, doc, reraise=True)
	if message:
		problems.append((OTHER, message))

	result, message = capture(document_customer_problems, doc, reraise=True)
	for dt, name, labels in (result or (None, []))[1]:
		problems.append((CUSTOMER, _("{0} {1} needs: {2}").format(
			_(dt), frappe.utils.get_link_to_form(dt, name), ", ".join(labels)
		)))
	if message:
		problems.append((CUSTOMER, message))

	_value, message = capture(validate_payment_means, doc, reraise=True)
	if message:
		problems.append((PAYMENT, message))

	from einvoice_erpgulf.countries.ae.transaction_types import transaction_type_problems

	result, message = capture(transaction_type_problems, doc, reraise=True)
	for problem in (result or (None, []))[1]:
		problems.append((TRANSACTION, problem))
	if message:
		problems.append((TRANSACTION, message))

	if not dry_run:
		return problems
	adapter, message = capture(get_adapter, settings)
	if message:
		problems.append((SETUP, message))
	elif adapter:
		found, message = capture(adapter.einvoice_problems, doc, {group for group, _m in problems})
		problems += found or []
		if message:
			problems.append((OTHER, message))
	return problems


def render(doc, problems, allow_force=True):
	sections = []
	for group, (title, hint) in GROUPS.items():
		messages = [message for g, message in problems if g == group]
		if not messages:
			continue
		title, hint = _(title), _(hint)
		items = "".join(f"<li>{m}</li>" for m in messages)
		sections.append(
			f"""<section class="einv-pc-group">
				<div class="einv-pc-head"><span class="einv-pc-title">{title}</span>
				<span class="einv-pc-count">{len(messages)}</span></div>
				<p class="einv-pc-hint">{hint}</p>
				<ul class="einv-pc-list">{items}</ul>
			</section>"""
		)
	lead = _(
		"Sales Invoice {0} was not submitted. Its e-invoice cannot be created until the "
		"points below are fixed. Fix them, then submit again."
	).format(frappe.bold(frappe.utils.escape_html(doc.name)))
	force = _(
		"If it must be submitted now, use Force Submit. The e-invoice will then show as "
		"failed until these points are fixed and it is sent again."
	) if allow_force else ""
	return f"""<style>
		.einv-pc {{ display: flex; flex-direction: column; gap: 12px; }}
		.einv-pc-lead {{ margin: 0; color: var(--text-color); }}
		.einv-pc-group {{ border: 1px solid var(--border-color); border-radius: var(--border-radius-md, 8px);
			padding: 10px 14px; background: var(--fg-color); }}
		.einv-pc-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
		.einv-pc-title {{ font-weight: 600; color: var(--heading-color, var(--text-color)); }}
		.einv-pc-count {{ min-width: 22px; padding: 1px 8px; border-radius: 999px; text-align: center;
			font-size: var(--text-xs, 11px); font-weight: 600; color: var(--red-700, #b42318);
			background: var(--red-50, #fef3f2); font-variant-numeric: tabular-nums; }}
		.einv-pc-hint {{ margin: 4px 0 6px; font-size: var(--text-sm, 12px); color: var(--text-muted); }}
		.einv-pc-list {{ margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }}
		.einv-pc-list li {{ color: var(--text-color); overflow-wrap: anywhere; }}
		.einv-pc-force {{ margin: 0; font-size: var(--text-sm, 12px); color: var(--text-muted); }}
	</style>
	<div class="einv-pc">
		<p class="einv-pc-lead">{lead}</p>
		{"".join(sections)}
		{f'<p class="einv-pc-force">{force}</p>' if force else ""}
	</div>"""


def validate_sales_invoice_einvoice(doc, method=None):
	"""Sales Invoice before_submit."""
	problems = einvoice_problems(doc, dry_run=submitted_by_user() or bool(doc.flags.get(FORCE_FLAG)))
	if not problems:
		return
	if doc.flags.get(FORCE_FLAG):
		_record_force_submit(doc, problems)
		return
	# The pop-up shows the designed message; the error itself carries the
	# reasons as short plain text (what code that submits invoices itself,
	# e.g. the e-commerce automation, logs and shows).
	# Force Submit button only for the roles in E-Invoice Settings.
	allow_force = can_force_submit()
	frappe.msgprint(
		render(doc, problems, allow_force),
		title=_("E-Invoice cannot be created"),
		indicator="red",
		wide=True,
		primary_action={
			"label": _("Force Submit {0}").format(doc.name),
			"client_action": "einvoice_force_submit",
			"args": {"doctype": doc.doctype, "name": doc.name},
		} if allow_force else None,
	)
	raise frappe.ValidationError(plain_text(doc, problems))


def plain_text(doc, problems):
	reasons = "; ".join(
		frappe.utils.strip_html(f"{_(GROUPS[group][0])}: {message}") for group, message in problems
	)
	return _("E-invoice cannot be created for Sales Invoice {0}: {1}").format(doc.name, reasons)


def _record_force_submit(doc, problems):
	reasons = "".join(f"<li>{_(GROUPS[g][0])}: {m}</li>" for g, m in problems)
	doc.add_comment(
		"Comment",
		_("Submitted with Force Submit although its e-invoice cannot be created yet:") + f"<ul>{reasons}</ul>",
	)


@frappe.whitelist()
def force_submit_sales_invoice(name: str):
	"""Force Submit button: submit the invoice even though its e-invoice
	cannot be created yet. Submit permission, and an active role in
	E-Invoice Settings > Force Submit Roles."""
	if not can_force_submit():
		frappe.throw(
			_("Force Submit is allowed only for the roles set in E-Invoice Settings."),
			frappe.PermissionError,
		)
	doc = frappe.get_doc("Sales Invoice", name)
	doc.check_permission("submit")
	if doc.docstatus != 0:
		frappe.throw(_("Sales Invoice {0} is not a draft, so it cannot be submitted.").format(name))
	doc.flags[FORCE_FLAG] = True
	doc.submit()
	return doc.name
