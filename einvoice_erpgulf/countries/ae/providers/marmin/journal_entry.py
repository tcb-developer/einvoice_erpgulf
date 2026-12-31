"""E-invoice for a Credit Note Journal Entry (UAE, Marmin).

Finance posts rebates, price support and similar credits to customers as a
Journal Entry with Entry Type "Credit Note". It has no items and no original
invoice, so it is sent to Marmin as a stand-alone sales credit note:

* one line: the service item chosen in "Select Item", quantity 1, rate =
  the entry value (the customer's amount, less any VAT line, so VAT is not
  added twice);
* reason VD (volume discount), the one reason Marmin accepts without
  billing_reference, and no reference invoice;
* sent under the Journal Entry's own number.

Nothing here posts to the books: the Journal Entry already did. The credit
note is built as an unsaved Sales Invoice so the Marmin adapter's existing
credit note code (party, lines, VAT, type code) is reused as is.

The e-invoice is sent in the background after submit. If it fails, the
"Create E-Invoice" button sends it again. Select Item and VAT Category are
read-only after submit (Finance, 27 Nov 2026), so they are chosen before
submit; the form makes Select Item mandatory.
"""

import json

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.utils import cint, flt

DOCTYPE = "Journal Entry"
ITEM_GROUP = "Credit Note Services"
REASON_VOLUME_DISCOUNT = "VD-Void"  # option label of custom_credit_note_reason_code; code "VD"
VAT_STANDARD = "S - Standard rated"
VAT_NOT_SUBJECT = "O - Not subject to VAT"

STATUS_QUEUED = "Queued"
STATUS_SUCCESS = "Success"
STATUS_FAILED = "Not Submitted"

SEND_QUEUE = "short"
SEND_JOB_TIMEOUT = 300
LOCK_TIMEOUT = 300


# ------------------------------------------------------------- eligibility
def _has_fields(doc):
    return bool(doc.meta.get_field("custom_einvoice_item"))


def is_credit_note_entry(doc):
    return doc.get("voucher_type") == "Credit Note" and not cint(doc.get("is_system_generated"))


def einvoicing_enabled(company):
    return bool(company and frappe.db.get_value("Company", company, "custom_einvoice_enabled"))


def applies(doc):
    """Credit Note entry, on a site with the fields, for a company with
    e-invoicing switched on, whose customer is not a B2C customer."""
    return (
        _has_fields(doc)
        and is_credit_note_entry(doc)
        and einvoicing_enabled(doc.company)
        and not is_b2c_entry(doc)
    )


def is_b2c_entry(doc):
    """The entry's one customer has Is B2C Customer ticked: no e-invoice."""
    from einvoice_erpgulf.core.validation import is_b2c_customer

    return is_b2c_customer(_single_customer(doc))


def has_document_id(doc):
    value = (doc.get("custom_document_id") or "").strip()
    return bool(value) and value.upper() != "NOT SUBMITTED"


# ---------------------------------------------------------------- amounts
def _customers(doc):
    return {
        row.party
        for row in doc.get("accounts") or []
        if row.get("party_type") == "Customer" and row.get("party")
    }


def _customer_count_message(count):
    return _(
        "A Credit Note Journal Entry for e-invoicing needs exactly one customer "
        "in its Accounting Entries; {0} found."
    ).format(count)


def _single_customer(doc):
    """The entry's one customer, or None. Never shows a message: the form
    preview runs on every change, and a frappe.throw caught here would still
    leave its popup queued for the browser."""
    customers = _customers(doc)
    return next(iter(customers)) if len(customers) == 1 else None


def customer_of(doc):
    customers = _customers(doc)
    if len(customers) != 1:
        frappe.throw(_customer_count_message(len(customers)), title=_("E-Invoice"))
    return customers.pop()


def _tax_accounts(doc):
    """VAT accounts on the entry: Account Type "Tax", or a ledger directly
    under a "Tax" group such as "2300 - Duties and Taxes". Finance posts VAT
    to "Vat Output Tax Account - NCS", whose own Account Type is blank."""
    accounts = {row.account for row in doc.get("accounts") or [] if row.get("account")}
    if not accounts:
        return set()
    rows = frappe.get_all(
        "Account",
        filters={"name": ["in", list(accounts)]},
        fields=["name", "account_type", "parent_account"],
    )
    parents = {row.parent_account for row in rows if row.parent_account}
    tax_groups = set(
        frappe.get_all(
            "Account", filters={"name": ["in", list(parents)], "account_type": "Tax"}, pluck="name"
        )
    ) if parents else set()
    return {
        row.name
        for row in rows
        if row.account_type == "Tax" or (not row.account_type and row.parent_account in tax_groups)
    }


def amounts(doc, customer=None):
    """(customer amount, VAT amount, net amount) of the entry, all positive."""
    customer = customer or customer_of(doc)
    tax_accounts = _tax_accounts(doc)
    gross = abs(
        sum(
            flt(row.credit) - flt(row.debit)
            for row in doc.accounts
            if row.get("party_type") == "Customer" and row.get("party") == customer
        )
    )
    vat = abs(sum(flt(row.debit) - flt(row.credit) for row in doc.accounts if row.account in tax_accounts))
    return gross, vat, flt(gross - vat, 2)


# UAE standard VAT rate, used when the entry's VAT account has no Tax Rate
# (Finance's "Vat Output Tax Account - NCS" has none).
STANDARD_VAT_RATE = 5.0
VAT_TOLERANCE = 0.01


def _vat_rate(doc):
    """(rate, from_account): the Tax Rate of the entry's VAT account, or the
    UAE standard rate when the account has none (or several differ)."""
    tax_accounts = _tax_accounts(doc)
    rates = {
        flt(rate)
        for rate in frappe.get_all(
            "Account", filters={"name": ["in", list(tax_accounts)]}, pluck="tax_rate"
        )
        if flt(rate) > 0
    } if tax_accounts else set()
    if len(rates) == 1:
        return rates.pop(), True
    return STANDARD_VAT_RATE, False


def vat_mismatch(doc):
    """None when the entry's VAT matches its amount, else a dict with the
    figures. Only entries with a VAT line are checked."""
    customer = _single_customer(doc)
    if not customer:
        return None
    _gross, vat, net = amounts(doc, customer)
    if not vat:
        return None
    rate, from_account = _vat_rate(doc)
    expected = flt(net * rate / 100, 2)
    # Rounded before comparing: 16.66 vs 16.67 is 0.0100000001 in floats.
    if flt(abs(flt(vat, 2) - expected), 2) <= VAT_TOLERANCE:
        return None
    return frappe._dict(net=net, vat=flt(vat, 2), rate=rate, expected=expected, from_account=from_account)


def vat_mismatch_message(doc, m):
    currency = frappe.get_cached_value("Company", doc.company, "default_currency")
    fmt = lambda v: frappe.utils.fmt_money(v, currency=currency)  # noqa: E731
    rate_note = (
        _("tax rate of the VAT account")
        if m.from_account
        else _("UAE standard rate; the VAT account has no Tax Rate set")
    )
    return _(
        "The VAT on this Credit Note does not match its amount, so it cannot be "
        "submitted or sent for e-invoicing.<br><br>"
        "<table class='table table-bordered' style='width:auto'>"
        "<tr><td>Amount before VAT</td><td class='text-right'>{0}</td></tr>"
        "<tr><td>VAT rate ({1})</td><td class='text-right'>{2}%</td></tr>"
        "<tr><td>Correct VAT</td><td class='text-right'><b>{3}</b></td></tr>"
        "<tr><td>VAT entered</td><td class='text-right'><b>{4}</b></td></tr>"
        "</table>"
        "Correct the VAT line (or the amount) in Accounting Entries, then submit again."
    ).format(fmt(m.net), rate_note, "{0:g}".format(flt(m.rate, 2)), fmt(m.expected), fmt(m.vat))


def validate_vat_amount(doc, method=None):
    """before_submit: block a Credit Note entry whose VAT is not the VAT
    rate x amount before VAT (Finance, 27 Nov 2026)."""
    if not applies(doc):
        return
    m = vat_mismatch(doc)
    if m:
        frappe.throw(vat_mismatch_message(doc, m), title=_("VAT amount does not match"))


def _category_code(category):
    return (category or "").split(" - ")[0].strip().upper()


def validate_vat_category(doc, method=None):
    """before_submit: the VAT Category must agree with the VAT line, or the
    e-invoice and the books disagree (UAT INV-2026-12589 shows the cost of
    that): S needs a VAT line, and a VAT line needs S."""
    if not applies(doc):
        return
    customer = _single_customer(doc)
    if not customer:
        return
    _gross, vat, _net = amounts(doc, customer)
    category = doc.get("custom_vat_category") or ""
    code = _category_code(category)
    if code == "S" and not vat:
        frappe.throw(
            _(
                "VAT Category is {0}, but the entry has no VAT line. The e-invoice would report 5% VAT "
                "that is not in the books.<br><br>Add the VAT line (5% of the amount) on the VAT account, "
                "or choose {1}, {2} or {3}."
            ).format(
                frappe.bold(category), frappe.bold("Z - Zero rated"), frappe.bold("E - Exempt from tax"),
                frappe.bold(VAT_NOT_SUBJECT),
            ),
            title=_("VAT Category does not match the VAT line"),
        )
    if vat and code and code != "S":
        currency = frappe.get_cached_value("Company", doc.company, "default_currency")
        frappe.throw(
            _(
                "The entry has a VAT line of {0}, but VAT Category is {1}. The e-invoice would report no VAT "
                "while the books have it.<br><br>Choose {2}, or remove the VAT line."
            ).format(
                frappe.bold(frappe.utils.fmt_money(vat, currency=currency)), frappe.bold(category),
                frappe.bold(VAT_STANDARD),
            ),
            title=_("VAT Category does not match the VAT line"),
        )


def _row_amount(row):
    """Signed amount of a row in its account currency (debit positive)."""
    return flt(row.get("debit_in_account_currency")) - flt(row.get("credit_in_account_currency"))


def vat_correction(doc):
    """What a Credit Note entry's VAT should be, for the correction pop-up on
    save; None when nothing needs changing. The base is the entry's ledger
    rows (not the customer and not VAT rows): with a VAT line the VAT must be
    rate x that amount and the customer the two together, and the VAT
    Category must be S; without one, S becomes O (the default rule)."""
    if not applies(doc):
        return None
    customer = _single_customer(doc)
    if not customer:
        return None
    tax_accounts = _tax_accounts(doc)
    customer_rows = [r for r in doc.accounts if r.get("party_type") == "Customer" and r.get("party") == customer]
    tax_rows = [r for r in doc.accounts if r.get("account") in tax_accounts]
    ledger_rows = [r for r in doc.accounts if r.get("account") and r not in customer_rows and r not in tax_rows]
    net = flt(abs(sum(_row_amount(r) for r in ledger_rows)), 2)
    vat = flt(abs(sum(_row_amount(r) for r in tax_rows)), 2)
    customer_amount = flt(abs(sum(_row_amount(r) for r in customer_rows)), 2)
    category = doc.get("custom_vat_category") or ""
    code = _category_code(category)
    rate, _from_account = _vat_rate(doc)

    out = frappe._dict(rows=[], category=None, net=net, rate=rate, currency=frappe.get_cached_value(
        "Company", doc.company, "default_currency"))
    if vat and code and code != "S":
        out.category = (category, VAT_STANDARD)
    elif not vat and code == "S":
        out.category = (category, VAT_NOT_SUBJECT)

    if vat and net and not cint(doc.get("multi_currency")):
        correct_vat = flt(net * rate / 100, 2)
        correct_total = flt(net + correct_vat, 2)
        if len(tax_rows) == 1 and abs(vat - correct_vat) > VAT_TOLERANCE:
            row = tax_rows[0]
            field = "credit_in_account_currency" if _row_amount(row) < 0 else "debit_in_account_currency"
            out.rows.append(frappe._dict(row=row.name, field=field, label=_("VAT ({0})").format(row.account),
                                         current=vat, correct=correct_vat))
        if len(customer_rows) == 1 and abs(customer_amount - correct_total) > VAT_TOLERANCE and (
            out.rows or abs(vat - correct_vat) <= VAT_TOLERANCE
        ):
            row = customer_rows[0]
            field = "debit_in_account_currency" if _row_amount(row) > 0 else "credit_in_account_currency"
            out.rows.append(frappe._dict(row=row.name, field=field, label=_("Customer {0}").format(customer),
                                         current=customer_amount, correct=correct_total))
    return out if (out.rows or out.category) else None


@frappe.whitelist()
def get_vat_correction(doc):
    """For the form: the correction pop-up's figures for the unsaved entry."""
    doc = frappe.get_doc(json.loads(doc) if isinstance(doc, str) else doc)
    return vat_correction(doc)


@frappe.whitelist()
def log_ignored_vat_correction(name):
    """After a save where the user chose Ignore in the correction pop-up: a
    comment on the entry saying which suggestions were not applied."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    fix = vat_correction(doc)
    if not fix:
        return
    money = lambda v: frappe.utils.fmt_money(v, currency=fix.currency)  # noqa: E731
    lines = []
    if fix.category:
        lines.append(_("VAT Category: {0} (suggested {1})").format(
            frappe.bold(fix.category[0] or _("empty")), frappe.bold(fix.category[1])))
    for row in fix.rows:
        lines.append(_("{0}: {1} (suggested {2})").format(row.label, frappe.bold(money(row.current)), frappe.bold(money(row.correct))))
    items = "".join(f"<li>{line}</li>" for line in lines)
    doc.add_comment("Comment", f"<b>{_('Correction Suggestions ignored')}</b><ul>{items}</ul>")


def default_vat_category(doc):
    customer = _single_customer(doc)
    if not customer:
        return None
    _gross, vat, _net = amounts(doc, customer)
    return VAT_STANDARD if vat else VAT_NOT_SUBJECT


# ------------------------------------------------------------ doc events
def validate(doc, method=None):
    # Nothing of the e-invoice on a company with e-invoicing switched off.
    if not applies(doc):
        return
    if not doc.get("custom_vat_category"):
        doc.custom_vat_category = default_vat_category(doc)
    # Finance point 6 (01 Dec 2026): a mapped ledger picks its Select Item.
    from einvoice_erpgulf.countries.ae.providers.marmin.credit_note_items import fill_select_item

    fill_select_item(doc)
    _check_item(doc)
    # Shown once on save, not on every field change; saving is not blocked.
    customers = _customers(doc)
    if len(customers) != 1:
        frappe.msgprint(_customer_count_message(len(customers)), title=_("E-Invoice"), indicator="orange")


def _check_item(doc):
    item = doc.get("custom_einvoice_item")
    if not item:
        return
    row = frappe.db.get_value("Item", item, ["is_stock_item", "disabled", "item_group"], as_dict=True)
    if not row or cint(row.is_stock_item) or cint(row.disabled) or row.item_group != ITEM_GROUP:
        frappe.throw(
            _("Select Item must be an enabled service item of the item group {0}.").format(ITEM_GROUP),
            title=_("E-Invoice"),
        )


def on_submit(doc, method=None):
    if not applies(doc):
        return
    if not doc.get("custom_einvoice_item"):
        doc.db_set("custom_einvoice_status", STATUS_FAILED, update_modified=False)
        frappe.msgprint(
            _("No item selected, so no e-invoice was created. Select Item, save, then click Create E-Invoice."),
            alert=True,
            indicator="orange",
        )
        return
    doc.db_set("custom_einvoice_status", STATUS_QUEUED, update_modified=False)
    frappe.enqueue(
        "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.send_job",
        queue=SEND_QUEUE,
        timeout=SEND_JOB_TIMEOUT,
        enqueue_after_commit=True,
        job_id=f"einvoice_je::{doc.name}",
        deduplicate=True,
        name=doc.name,
    )
    frappe.msgprint(
        _("The e-invoice is being created in the background. Its status will show on this entry shortly."),
        alert=True,
        indicator="blue",
    )


def before_cancel(doc, method=None):
    if not (_has_fields(doc) and is_credit_note_entry(doc)):
        return
    if doc.get("custom_einvoice_status") == STATUS_QUEUED or _locked(doc.name):
        frappe.throw(
            _("The e-invoice for this entry is being created right now. Wait a minute, reload and try again."),
            title=_("Cancellation not allowed"),
        )
    reporting = (doc.get("custom_reporting_status") or "").strip().lower()
    if has_document_id(doc) and reporting not in ("failed", "rejected"):
        frappe.throw(
            _(
                "This entry already has an e-invoice (Document ID {0}) and cannot be cancelled."
            ).format(doc.custom_document_id),
            title=_("Cancellation not allowed"),
        )


# ---------------------------------------------------------------- sending
def _lock_key(name):
    return f"einvoice_je_send_lock::{name}"


def _locked(name):
    return bool(frappe.cache.get_value(_lock_key(name)))


def send_job(name):
    send_now(name, interactive=False)


def send_now(name, interactive=False):
    key = _lock_key(name)
    if _locked(name):
        if interactive:
            frappe.throw(_("This e-invoice is already being created. Wait a minute, then reload."))
        return {"result": "locked"}
    frappe.cache.set_value(key, 1, expires_in_sec=LOCK_TIMEOUT)
    try:
        return _send(name, interactive)
    finally:
        frappe.cache.delete_value(key)
        frappe.publish_realtime(
            "einvoice_send_finished", {"doctype": DOCTYPE, "name": name}, after_commit=True
        )


def _send(name, interactive):
    doc = frappe.get_doc(DOCTYPE, name)
    if doc.docstatus != 1 or not applies(doc):
        if doc.get("custom_einvoice_status") == STATUS_QUEUED:
            doc.db_set("custom_einvoice_status", STATUS_FAILED, update_modified=False)
            frappe.db.commit()  # nosemgrep: frappe-manual-commit
        return {"result": "skipped"}

    if has_document_id(doc):
        if interactive:
            frappe.msgprint(
                _("This entry already has an e-invoice (Document ID {0}).").format(doc.custom_document_id),
                title=_("E-Invoice"),
            )
        return {"result": "already_sent"}

    # An entry submitted before e-invoicing was switched on has no e-invoice
    # status at all (on_submit sets one for every entry it handles): never send it.
    if not doc.get("custom_einvoice_status"):
        message = _(
            "Journal Entry {0} was submitted before e-invoicing was switched on (or while it was off), "
            "so it is not sent for e-invoicing."
        ).format(doc.name)
        if interactive:
            frappe.throw(message, title=_("E-Invoice"))
        return {"result": "not_einvoice"}

    attempts = cint(doc.get("custom_einvoice_send_attempts")) + 1

    # Entries submitted before the VAT check existed: never send a wrong VAT.
    mismatch = vat_mismatch(doc)
    if mismatch:
        message = vat_mismatch_message(doc, mismatch)
        _record_failure(doc, attempts - 1, frappe.utils.strip_html(message))
        if interactive:
            frappe.throw(message, title=_("VAT amount does not match"))
        return {"result": "failed", "message": "vat_mismatch"}

    try:
        adapter, status_code, response_data = post_credit_note(doc)
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), f"E-Invoice Journal Entry Error - {name}")
        _record_failure(doc, attempts, str(e))
        if interactive:
            frappe.msgprint(_("E-Invoice creation failed: {0}").format(str(e)), title=_("E-Invoice"), indicator="red")
        return {"result": "failed", "message": str(e)}

    response_text = _response_text(response_data)
    existing_id = adapter.existing_document_id_from_response(status_code, response_data)
    if existing_id:
        _record_success(doc, attempts, response_text, existing_id, None)
        return {"result": "already_at_provider", "document_id": existing_id}

    parsed = adapter.parse_submit_response(status_code, response_data)
    if parsed.get("success"):
        _record_success(doc, attempts, response_text, parsed.get("document_id"), parsed.get("reporting_status"))
        if interactive:
            frappe.msgprint(_("E-Invoice created."), title=_("E-Invoice"), indicator="green")
        return {"result": "sent", "document_id": parsed.get("document_id")}

    frappe.log_error(f"HTTP {status_code}\n\n{response_text}", f"E-Invoice Not Accepted - {name}")
    _record_failure(doc, attempts, response_text)
    if interactive:
        frappe.msgprint(
            _("Marmin did not accept the e-invoice: {0}").format(frappe.utils.escape_html(response_text[:1000])),
            title=_("E-Invoice"),
            indicator="red",
        )
    return {"result": "failed", "message": response_text}


def post_credit_note(doc):
    """Build the credit note for this entry and POST it to the provider:
    (adapter, status code, response). Also used by Fix and Resubmit
    (core/resubmit.py)."""
    from einvoice_erpgulf.core.provider_settings import get_active_provider_settings
    from einvoice_erpgulf.core.registry import get_adapter

    settings = get_active_provider_settings(doc.company)
    adapter = get_adapter(settings)
    if not hasattr(adapter, "_submit_credit_note"):
        frappe.throw(_("The e-invoice provider of {0} cannot send credit notes.").format(doc.company))
    credit_note = build_credit_note(doc)
    # Keep the outgoing JSON on the Journal Entry, not on the unsaved credit note.
    base_save = adapter.save_outgoing_payload
    adapter.save_outgoing_payload = lambda _cn, payload: base_save(doc, payload)
    status_code, response_data = adapter.submit_invoice("Sales Invoice", credit_note)
    return adapter, status_code, response_data


def _response_text(response_data):
    if isinstance(response_data, (dict, list)):
        return json.dumps(response_data, default=str)
    return str(response_data or "")


def _record_failure(doc, attempts, response_text):
    doc.db_set(
        {
            "custom_einvoice_status": STATUS_FAILED,
            "custom_submit_response": response_text,
            "custom_einvoice_send_attempts": attempts,
        },
        update_modified=False,
    )
    frappe.db.commit()  # nosemgrep: frappe-manual-commit


def _record_success(doc, attempts, response_text, document_id, reporting_status):
    doc.db_set(
        {
            "custom_einvoice_status": STATUS_SUCCESS,
            "custom_submit_response": response_text,
            "custom_document_id": document_id,
            "custom_reporting_status": (reporting_status or "pending").lower(),
            "custom_einvoice_send_attempts": attempts,
        },
        update_modified=False,
    )
    frappe.db.commit()  # nosemgrep: frappe-manual-commit


# ------------------------------------------------------ credit note body
def build_credit_note(doc):
    """Unsaved return Sales Invoice carrying what the Marmin credit note
    builder reads. Never inserted."""
    item_code = doc.get("custom_einvoice_item")
    if not item_code:
        frappe.throw(_("Select Item before creating the e-invoice."), title=_("E-Invoice"))
    _check_item(doc)

    customer = customer_of(doc)
    gross, vat, net = amounts(doc)
    if net <= 0:
        frappe.throw(_("The entry has no amount for the customer to send as an e-invoice."), title=_("E-Invoice"))

    vat_category = doc.get("custom_vat_category") or default_vat_category(doc)
    if vat_category == VAT_STANDARD:
        # The VAT account's Tax Rate, else 5%. Not VAT / net: on small amounts
        # that rounds off the rate (1.43 / 28.57 = 5.01%) and Marmin rejects
        # anything but 5.00 for S. validate_vat_amount already checked the VAT.
        vat_rate = _vat_rate(doc)[0]
    else:
        vat_rate = round(vat / net * 100, 2) if vat else 0

    item = frappe.get_cached_doc("Item", item_code)
    company_currency = frappe.get_cached_value("Company", doc.company, "default_currency")

    cn = frappe.new_doc("Sales Invoice")
    cn.name = doc.name
    cn.update(
        {
            "is_return": 1,
            "company": doc.company,
            "customer": customer,
            # Same address a Sales Invoice gets: the customer's primary
            # address, even when Customer Primary Address is empty.
            "customer_address": get_default_address("Customer", customer),
            "posting_date": doc.posting_date,
            "posting_time": frappe.utils.get_time(doc.creation).strftime("%H:%M:%S") if doc.creation else None,
            "due_date": doc.posting_date,
            "currency": company_currency,
            "custom_vat_category": vat_category,
            "custom_credit_note_reason_code": REASON_VOLUME_DISCOUNT,
            "remarks": doc.get("user_remark"),
        }
    )
    cn.set("items", [])
    cn.append(
        "items",
        {
            "item_code": item.name,
            "item_name": item.item_name,
            "description": item.item_name,
            "uom": item.stock_uom,
            "stock_uom": item.stock_uom,
            "conversion_factor": 1,
            "qty": -1,
            "rate": net,
            "net_rate": net,
            "amount": -net,
            "net_amount": -net,
        },
    )
    cn.set("taxes", [])
    cn.append("taxes", {"charge_type": "On Net Total", "rate": vat_rate, "description": "VAT"})
    # User Remark goes on the e-invoice as its note; Finance types the period
    # the credit note covers there (01 Dec 2026).
    cn.flags.einvoice_note = (doc.get("user_remark") or "").strip()
    return cn


def preview(doc):
    """What the e-invoice line will be, for the form."""
    customers = _customers(doc)
    if len(customers) != 1:
        return {"error": _customer_count_message(len(customers))}
    customer = next(iter(customers))
    gross, vat, net = amounts(doc, customer)
    category = doc.get("custom_vat_category") or default_vat_category(doc)
    return {
        "item": doc.get("custom_einvoice_item"),
        "customer": customer,
        "customer_name": frappe.db.get_value("Customer", customer, "customer_name"),
        "qty": 1,
        "rate": net,
        "vat": vat if vat else (round(net * 0.05, 2) if category == VAT_STANDARD else 0),
        "vat_category": category,
        "total": gross if vat else (round(net * 1.05, 2) if category == VAT_STANDARD else net),
    }


# ------------------------------------------------------- form endpoints
@frappe.whitelist()
def create_einvoice(name: str):
    """Create E-Invoice button."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("submit")
    if not applies(doc):
        frappe.throw(_("E-invoicing does not apply to this entry."))
    return send_now(name, interactive=True)


@frappe.whitelist()
def get_preview(doc: str | dict):
    doc = frappe.get_doc(json.loads(doc) if isinstance(doc, str) else doc)
    doc.check_permission("read")
    return preview(doc)


@frappe.whitelist()
def refresh_status(name: str):
    """Get Status button."""
    from einvoice_erpgulf.core.status_sync import refresh_invoice_status

    frappe.get_doc(DOCTYPE, name).check_permission("read")
    return refresh_invoice_status(DOCTYPE, name)


def ensure_item_group():
    """after_migrate: the item group that holds the credit note service items."""
    if not frappe.db.exists("DocType", "Item Group") or frappe.db.exists("Item Group", ITEM_GROUP):
        return
    parent = frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ["in", ["", None]]}, "name")
    frappe.get_doc(
        {"doctype": "Item Group", "item_group_name": ITEM_GROUP, "parent_item_group": parent, "is_group": 0}
    ).insert(ignore_permissions=True)
