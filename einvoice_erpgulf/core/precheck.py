"""Sales Invoice submit: can its e-invoice be created?

Runs every basic e-invoice check before the invoice is submitted (company
with e-invoicing switched on only) and lists all the reasons at once in one
pop-up, instead of stopping at the first one. Nothing is sent: the
provider's adapter builds its payload as a dry run (einvoice_problems).

The pop-up has a Force Submit button (public/js/einvoice_force_submit.js):
the invoice is then submitted anyway, the reasons are kept as a comment on
it, and the e-invoice send that follows shows as failed until fixed.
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

# Order and wording of the pop-up sections: (title, what to do).
GROUPS = {
	SETUP: (_("E-invoicing setup"), _("Ask the person who manages e-invoicing to fix the company's e-invoicing setup.")),
	CUSTOMER: (_("Customer details"), _("Open the customer or its address, fill these in and save.")),
	PAYMENT: (_("Payment Means"), _("Change the Payment Means on this invoice, or complete the company's bank details.")),
	TRANSACTION: (_("Transaction Type details"), _("Fill these in, or remove the Transaction Type if it does not apply.")),
	SELLER: (_("Company details"), _("These are on your own company's record or address.")),
	ITEMS: (_("Item rows"), _("Correct these rows on this invoice.")),
	OTHER: (_("Other e-invoice details"), _("Correct these on this invoice.")),
}

FORCE_FLAG = "einvoice_force_submit"


def _message_text(entry):
	if isinstance(entry, str):
		try:
			entry = json.loads(entry)
		except Exception:
			return entry
	return (entry or {}).get("message") or ""


def capture(fn, *args, log_errors=True, **kwargs):
	"""Run one check. Returns (value, message): message is the text it would
	have shown when it stops the document, else None. Its pop-up is removed,
	so only the combined pop-up is shown. Errors that are not validation
	messages are logged and never block the invoice."""
	log = frappe.local.message_log
	before = len(log)
	try:
		return fn(*args, **kwargs), None
	except frappe.ValidationError as e:
		shown = [_message_text(m) for m in log[before:]]
		return None, (shown[-1] if shown and shown[-1] else str(e)) or _("Unknown problem")
	except Exception:
		if log_errors:
			frappe.log_error(frappe.get_traceback(), "E-Invoice Submit Pre-check Error")
		return None, None
	finally:
		del log[before:]


def einvoice_problems(doc):
	"""[(group, message)] that stop this Sales Invoice's e-invoice. Empty when
	it can be created, or when the company has e-invoicing switched off."""
	company = frappe.db.get_value(
		"Company", doc.company, ["custom_einvoice_enabled", "custom_einvoice_provider", "country"], as_dict=True
	)
	if not company or not company.custom_einvoice_enabled:
		return []

	from einvoice_erpgulf.core.provider_settings import get_active_provider_settings
	from einvoice_erpgulf.core.registry import assert_provider_registered, get_adapter, get_profile_for_country
	from einvoice_erpgulf.core.validation import document_customer_problems, validate_payment_means

	# Without a working setup nothing else can be checked.
	settings, message = capture(get_active_provider_settings, doc.company)
	if not message:
		_value, message = capture(assert_provider_registered, company.custom_einvoice_provider, company=doc.company)
	if message:
		return [(SETUP, message)]

	problems = []
	_value, message = capture(get_profile_for_country(company.country).validate_document, doc)
	if message:
		problems.append((OTHER, message))

	result, message = capture(document_customer_problems, doc)
	for dt, name, labels in (result or (None, []))[1]:
		problems.append((CUSTOMER, _("{0} {1} needs: {2}").format(
			_(dt), frappe.utils.get_link_to_form(dt, name), ", ".join(labels)
		)))
	if message:
		problems.append((CUSTOMER, message))

	_value, message = capture(validate_payment_means, doc)
	if message:
		problems.append((PAYMENT, message))

	if company.country == "United Arab Emirates":
		from einvoice_erpgulf.countries.ae.transaction_types import transaction_type_problems

		result, message = capture(transaction_type_problems, doc)
		for problem in (result or (None, []))[1]:
			problems.append((TRANSACTION, problem))
		if message:
			problems.append((TRANSACTION, message))

	adapter, message = capture(get_adapter, settings)
	if message:
		problems.append((SETUP, message))
	elif adapter:
		found, message = capture(adapter.einvoice_problems, doc, {group for group, _m in problems})
		problems += found or []
		if message:
			problems.append((OTHER, message))
	return problems


def render(doc, problems):
	sections = []
	for group, (title, hint) in GROUPS.items():
		messages = [message for g, message in problems if g == group]
		if not messages:
			continue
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
		"This Sales Invoice was not submitted. Its e-invoice cannot be created until the "
		"points below are fixed. Fix them, then submit again."
	)
	force = _(
		"If it must be submitted now, use Force Submit. The e-invoice will then show as "
		"failed until these points are fixed and it is sent again."
	)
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
		<p class="einv-pc-force">{force}</p>
	</div>"""


def validate_sales_invoice_einvoice(doc, method=None):
	"""Sales Invoice before_submit."""
	problems = einvoice_problems(doc)
	if not problems:
		return
	if doc.flags.get(FORCE_FLAG):
		_record_force_submit(doc, problems)
		return
	frappe.throw(
		render(doc, problems),
		title=_("E-Invoice cannot be created"),
		wide=True,
		primary_action={
			"label": _("Force Submit"),
			"client_action": "einvoice_force_submit",
			"args": {"doctype": doc.doctype, "name": doc.name},
		},
	)


def _record_force_submit(doc, problems):
	reasons = "".join(f"<li>{GROUPS[g][0]}: {m}</li>" for g, m in problems)
	doc.add_comment(
		"Comment",
		_("Submitted with Force Submit although its e-invoice cannot be created yet:") + f"<ul>{reasons}</ul>",
	)


@frappe.whitelist()
def force_submit_sales_invoice(name: str):
	"""Force Submit button: submit the invoice even though its e-invoice
	cannot be created yet. Same submit permission as the Submit button."""
	doc = frappe.get_doc("Sales Invoice", name)
	if doc.docstatus != 0:
		frappe.throw(_("Sales Invoice {0} is not a draft, so it cannot be submitted.").format(name))
	doc.check_permission("submit")
	doc.flags[FORCE_FLAG] = True
	doc.submit()
	return doc.name
