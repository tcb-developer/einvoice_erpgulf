"""Validations hooked on Company and on Sales / Purchase Invoice."""
import frappe
from frappe import _
from einvoice_erpgulf.core.registry import assert_provider_registered, get_profile_for_country

def validate_company_provider(doc, method=None):
    """Company.validate: the chosen provider must have an adapter registered
    in hooks.py for the company's country. Refuse here, on the Company form,
    rather than later on Provider Settings or at invoice submit."""
    provider = doc.get("custom_einvoice_provider")
    if not provider:
        return
    profile = get_profile_for_country(doc.get("country"))
    assert_provider_registered(provider, country_code=profile.country_code)


def block_cancel_if_reported(doc, method=None):
    """before_cancel on Sales / Purchase Invoice: an invoice that reached the
    tax authority (or is on its way) cannot be cancelled in ERPNext; the only valid
    reversal is a credit / debit note that is itself reported."""
    reporting = (doc.get("custom_reporting_status") or "").strip().lower()
    einvoice = (doc.get("custom_einvoice_status") or "").strip().lower()

    # A send that is queued or running could still create the e-invoice.
    if doc.doctype == "Sales Invoice":
        from einvoice_erpgulf.core.submit_sales import STATUS_QUEUED, _has_document_id, is_send_in_progress
        if einvoice == STATUS_QUEUED.lower() or is_send_in_progress(doc.name):
            frappe.throw(
                _(
                    "The e-invoice for this invoice is being sent right now. "
                    "Wait a minute, reload the invoice and try again."
                ),
                title=_("Cancellation not allowed"),
            )
        # The last send got no clear answer (timeout, provider error), so the
        # e-invoice may already exist at the provider. While an automatic
        # retry is pending the invoice is still in transit (27 Nov 2026).
        next_retry = doc.get("custom_einvoice_next_retry")
        if (
            next_retry
            and einvoice == "not submitted"
            and reporting not in ("failed", "rejected")
            and not _has_document_id(doc.get("custom_document_id"))
        ):
            frappe.throw(
                _(
                    "The last attempt to send this invoice's e-invoice got no clear answer "
                    "from the e-invoicing provider, so the e-invoice may already have been "
                    "created there. It will be sent again automatically at {0}.<br><br>"
                    "To finish now, use <b>E-Invoice &gt; Send Invoice</b>. If the provider "
                    "then confirms the e-invoice, create a Credit Note instead of cancelling; "
                    "if it rejects the invoice, you can cancel it."
                ).format(frappe.utils.format_datetime(next_retry)),
                title=_("Cancellation not allowed"),
            )

    # Never accepted by the tax authority -> safe to cancel
    if reporting in ("failed", "rejected"):
        return
    if einvoice != "success" and reporting not in ("reported", "pending"):
        return

    frappe.throw(
        _(
            "This invoice has already been sent for e-invoicing "
            "(reporting status: {0}) and cannot be cancelled. "
            "Create a Credit Note (Return) against it instead."
        ).format(reporting or "awaiting"),
        title=_("Cancellation not allowed"),
    )


PURCHASE_ENABLED_FIELD = "custom_einvoice_purchase_enabled"


BANK_DETAIL_FIELDS = (
    ("custom_bank_beneficiary_name", "Beneficiary Name"),
    ("custom_bank_name", "Bank Name"),
    ("custom_bank_account_number", "Account Number"),
    ("custom_payee_iban", "IBAN"),
    ("custom_bank_swift_code", "SWIFT Code"),
)


def missing_company_bank_details(company):
    """Labels of the Bank Details for Credit Transfer still empty on the
    Company. They are not mandatory on the Company (01 Dec 2026); a Sales
    Invoice with Payment Means Code 30 - Credit transfer is stopped at submit
    while any is empty (marmin adapter payment_means_problem)."""
    values = frappe.db.get_value("Company", company, [field for field, _label in BANK_DETAIL_FIELDS], as_dict=True) or {}
    return [_(label) for field, label in BANK_DETAIL_FIELDS if not (values.get(field) or "").strip()]


def purchase_einvoicing_enabled(company):
    """Purchase Invoices go to e-invoicing only when the Company has
    e-invoicing on AND "Send Purchase Invoices for E-Invoicing" ticked."""
    if not company:
        return False
    values = frappe.db.get_value(
        "Company", company, ["custom_einvoice_enabled", PURCHASE_ENABLED_FIELD], as_dict=True
    )
    return bool(values and values.custom_einvoice_enabled and values.get(PURCHASE_ENABLED_FIELD))


def purchase_einvoicing_off_message(company):
    return _(
        "E-invoicing for Purchase Invoices is switched off for {0}. "
        "To switch it on, tick Send Purchase Invoices for E-Invoicing in the E-Invoicing section of the Company."
    ).format(company)


def validate_accredited_service_provider(doc, method=None):
    """Runs before a Sales/Purchase Invoice is submitted. """
    company_doc = frappe.get_doc("Company", doc.company)

    if not company_doc.custom_einvoice_enabled:
        return
    if doc.doctype == "Purchase Invoice" and not company_doc.get(PURCHASE_ENABLED_FIELD):
        return  # Purchase Invoice e-invoicing is switched off for this company

    provider = company_doc.custom_einvoice_provider
    if not provider:
        frappe.throw(_(
            "Select an E-Invoice Provider on {0} before submitting e-invoices."
        ).format(doc.company))

    # Fail here, with a clear message, rather than deep inside submit.
    assert_provider_registered(provider, company=doc.company)

    # Country rules (profile.validate_document) before anything is sent.
    get_profile_for_country(company_doc.country).validate_document(doc)

    has_settings = frappe.db.exists(
        "E-Invoice Provider Settings",
        {"company": doc.company, "provider": provider, "enabled": 1},
    )
    if not has_settings:
        frappe.throw(_(
            "No enabled E-Invoice Provider Settings found for {0} under {1}. "
            "Set up its credentials before submitting e-invoices."
        ).format(provider, doc.company))

    validate_party_address(doc)



def get_address_required_fields():
    # Email is optional (Newcom, 18 Dec 2026): neither Marmin nor the FTA
    # needs it - the e-invoice reaches the buyer over Peppol, and the Marmin
    # sandbox accepted an invoice without a buyer email (05 Nov 2026).
    # Phone is optional for the buyer too (Newcom, 19 Dec 2026): the Marmin
    # sales payload never sends the buyer's telephone. The seller's phone is
    # still required (Company address, checked by the Marmin adapter), and a
    # Supplier address still needs one (see validate_party_address).
    return [
        ("address_line1", _("Address Line 1")),
        ("city", _("City")),
        ("pincode", _("Postal Code")),
        ("country", _("Country")),
    ]

def _is_uae(country):
    return (country or "").strip().lower() in ("united arab emirates", "uae")


DEEMED_SUPPLY_ENDPOINT_ID = "9900000097"
TRADE_LICENSE = "Commercial/Trade license"


def _endpoint_digits(value):
    """'0235:9900000098' or ' 9900000098 ' -> '9900000098'."""
    return (value or "").strip().rpartition(":")[2].strip()


def is_tin_endpoint(value):
    """UAE TIN Peppol ID: 10 digits starting with 1 (customer on Peppol)."""
    value = _endpoint_digits(value)
    return len(value) == 10 and value.isdigit() and value.startswith("1")


def has_trn(tax_id):
    """A UAE TRN: 15 digits starting with 1."""
    digits = "".join(c for c in (tax_id or "") if c.isdigit())
    return len(digits) == 15 and digits.startswith("1")


def validate_customer_tin(doc, method=None):
    """Customer validate: the TIN (10 digits starting with 1) must agree with
    the first 10 digits of the TRN and with a Peppol ID that is a TIN."""
    tin = "".join((doc.get("custom_tin") or "").split())
    if doc.get("custom_tin") is not None:
        doc.custom_tin = tin
    if not tin:
        return
    if not is_tin_endpoint(tin):
        frappe.throw(_("TIN must be 10 digits starting with 1."), title=_("Invalid TIN"))
    trn = "".join(c for c in (doc.get("tax_id") or "") if c.isdigit())
    if has_trn(trn) and trn[:10] != tin:
        frappe.throw(_("TIN must match the first 10 digits of Tax ID."), title=_("Invalid TIN"))
    peppol = _endpoint_digits(doc.get("custom_peppol_id"))
    if is_tin_endpoint(peppol) and peppol != tin:
        frappe.throw(_("TIN must match the PEPPOL ID."), title=_("Invalid TIN"))


def split_buyer_identifier(value, scheme=None):
    """(identifier, scheme code, prefix) for a Buyer Identifier and its
    Buyer Identifier Scheme. Marmin wants the identifier without the scheme
    (31 Dec 2026): '0235:1050181849' -> ('1050181849', '0235', '0235'). A
    prefix that is not an ICD code is left in the identifier."""
    from einvoice_erpgulf.countries.ae.icd_schemes import scheme_code

    value = (value or "").strip()
    code = scheme_code(scheme)
    prefix = None
    head, sep, rest = value.partition(":")
    if sep and scheme_code(head.strip()) and head.strip() == head.strip()[:4] and rest.strip():
        prefix = head.strip()
        value = rest.strip()
        code = code or prefix
    return value, code, prefix


def validate_customer_buyer_identifier(doc, method=None):
    """Customer validate: Buyer Identifier holds the identifier only and its
    scheme goes in Buyer Identifier Scheme (an ICD code)."""
    from einvoice_erpgulf.countries.ae.icd_schemes import scheme_code, scheme_label

    scheme = (doc.get("custom_buyer_identifier_scheme") or "").strip()
    if scheme and not scheme_code(scheme):
        frappe.throw(_("Buyer Identifier Scheme is not valid."), title=_("Invalid Buyer Identifier"))
    value, code, prefix = split_buyer_identifier(doc.get("custom_buyer_identifier"), scheme)
    if prefix and scheme and prefix != scheme_code(scheme):
        frappe.throw(
            _("Buyer Identifier Scheme does not match the Buyer Identifier."),
            title=_("Invalid Buyer Identifier"),
        )
    if doc.get("custom_buyer_identifier") is not None:
        doc.custom_buyer_identifier = value
    if code:
        doc.custom_buyer_identifier_scheme = scheme_label(code)
    if code and not value:
        frappe.throw(_("Buyer Identifier is missing."), title=_("Invalid Buyer Identifier"))
    if code == "0235" and not is_tin_endpoint(value):
        frappe.throw(
            _("Buyer Identifier must be 10 digits starting with 1 for scheme 0235."),
            title=_("Invalid Buyer Identifier"),
        )


def split_buyer_identifier_prefixes():
    """after_migrate: move a scheme prefix typed into Buyer Identifier
    ('0235:1050181849') into Buyer Identifier Scheme. Idempotent."""
    from einvoice_erpgulf.countries.ae.icd_schemes import scheme_label

    if not frappe.db.has_column("Customer", "custom_buyer_identifier_scheme"):
        return 0
    rows = frappe.get_all(
        "Customer",
        filters={"custom_buyer_identifier": ["like", "%:%"]},
        fields=["name", "custom_buyer_identifier", "custom_buyer_identifier_scheme"],
    )
    fixed = 0
    for row in rows:
        value, code, prefix = split_buyer_identifier(
            row.custom_buyer_identifier, row.custom_buyer_identifier_scheme
        )
        if not prefix or code != prefix:
            continue
        frappe.db.set_value(
            "Customer",
            row.name,
            {"custom_buyer_identifier": value, "custom_buyer_identifier_scheme": scheme_label(code)},
            update_modified=False,
        )
        fixed += 1
    return fixed


def customer_identifier_missing(customer, endpoint_id, commercial=False):
    """Buyer identifiers a UAE customer still lacks, as labels for the
    pop-up; [] when nothing is missing or no check applies (Peppol ID empty,
    export endpoint, B2C customer, or a TIN on a non-commercial document).

    - 9900000097 (deemed supply): the customer's TRN only. PINT AE ibr-135-ae
      needs the buyer TRN for a non-TIN endpoint (exports excepted); Marmin
      approved it without a licence and rejected it without a TRN (sandbox,
      01 Dec 2026).
    - 9900000098 and any other non-TIN endpoint: TRN and the trade licence
      (type, number, authority), as in the MoF examples and ibr-101-ae. A
      customer with no TRN may have a Buyer Identifier instead (sent as
      party_identification_id, IBT-046): ibr-135-ae needs the buyer
      identifier or the VAT identifier; Marmin sandbox approved one without
      a TRN on 30 Dec 2026 (foreign buyer, CR / VAT number). A valid TIN in
      the Customer's TIN field counts too: Marmin sends it as the buyer tax
      identifier (PartyTaxScheme CompanyID, TaxScheme TIN), which satisfies
      ibr-135-ae (sandbox 31 Dec 2026, approved). Only UAE customers reach
      this check, and only they have the tin sent.
    - commercial=True (Commercial Invoice 480 / Commercial Credit Note 81):
      the trade licence for every customer, a TIN one too (ibr-136-ae;
      Marmin: "Buyer legal registration identifier is mandatory for out of
      scope invoices", sandbox 02 Dec 2026).
    An empty identifier type counts as Commercial/Trade license.
    customer is a Customer document or dict."""
    from einvoice_erpgulf.countries.ae.transaction_types import EXPORT_ENDPOINT_ID

    endpoint_id = _endpoint_digits(endpoint_id)
    if not endpoint_id or endpoint_id == EXPORT_ENDPOINT_ID or customer.get("custom_is_b2c_customer"):
        return []
    tin = is_tin_endpoint(endpoint_id)
    if tin and not commercial:
        return []

    missing = []
    if commercial or endpoint_id != DEEMED_SUPPLY_ENDPOINT_ID:
        id_type = (customer.get("custom_legal_registration_identifier_type") or "").strip()
        number = (customer.get("custom_trade_license_number") or customer.get("trade_licence_no") or "").strip()
        authority = (customer.get("custom_legal_registration_authority") or "").strip()
        if id_type and id_type != TRADE_LICENSE:
            missing.append(_("Legal Registration Identifier Type"))
        if not number:
            missing.append(_("Trade License Number"))
        if not authority:
            missing.append(_("Legal Registration Authority"))
    if not tin and not has_trn(customer.get("tax_id")):
        if endpoint_id == DEEMED_SUPPLY_ENDPOINT_ID:
            missing.append(_("Tax ID"))
        elif not (
            (customer.get("custom_buyer_identifier") or "").strip()
            or is_tin_endpoint(customer.get("custom_tin"))
        ):
            missing.append(_("Tax ID, TIN or Buyer Identifier"))
    return missing


def foreign_commercial_missing(customer):
    """What a customer outside the UAE still needs on a Commercial Invoice /
    Commercial Credit Note (480 / 81): its home-country commercial
    registration as Commercial/Trade license, number and issuing authority.
    Marmin: "Buyer legal registration identifier is mandatory for out of scope
    invoices" (sandbox 22 Dec 2026, Bahrain buyer: CR number + authority
    approved). Finance chose this route on 23 Dec 2026 (Vinayak's advice).
    customer is a Customer document or dict."""
    if customer.get("custom_is_b2c_customer"):
        return []
    missing = []
    id_type = (customer.get("custom_legal_registration_identifier_type") or "").strip()
    if id_type and id_type != TRADE_LICENSE:
        missing.append(_("Legal Registration Identifier Type"))
    if not (customer.get("custom_trade_license_number") or customer.get("trade_licence_no") or "").strip():
        missing.append(_("Trade License Number"))
    if not (customer.get("custom_legal_registration_authority") or "").strip():
        missing.append(_("Legal Registration Authority"))
    return missing


def is_commercial_document(doc):
    """Sales Invoice / Sales Order / Quotation that is (or will be) reported as
    a Commercial Invoice or Commercial Credit Note: the same rule as the
    e-invoice type code (print_details.is_commercial_invoice)."""
    from einvoice_erpgulf.countries.ae.print_details import is_commercial_invoice

    return is_commercial_invoice(doc)


B2C_FIELD = "custom_is_b2c_customer"


def is_b2c_customer(customer):
    """Customer has Is B2C Customer ticked: sales to it are not e-invoiced.
    UAE Electronic Invoicing Guidelines 6.2: supplies to natural persons not
    in business are out of scope, with no obligation to issue an Electronic
    Invoice (Newcom, 31 Dec 2026, INV-2026-13563 CASH CUSTOMER)."""
    if not customer or not frappe.get_meta("Customer").has_field(B2C_FIELD):
        return False
    return bool(frappe.db.get_value("Customer", customer, B2C_FIELD))


def b2c_customers():
    """Names of the customers with Is B2C Customer ticked."""
    if not frappe.get_meta("Customer").has_field(B2C_FIELD):
        return []
    return frappe.get_all("Customer", filters={B2C_FIELD: 1}, pluck="name")


def customer_einvoice_problems(customer, address_name=None, export=False, commercial=False):
    """What a customer still needs before its e-invoice can be sent, as a
    list of (doctype, name, [missing labels]). Empty when nothing is missing.
    Mirrors what the Marmin adapter needs for the buyer, so a document is
    stopped on submit instead of failing later at Marmin. An export needs no
    Peppol ID: the e-invoice uses Marmin's export endpoint 0235:9900000099."""
    from einvoice_erpgulf.countries.ae.profile import emirate_code

    if is_b2c_customer(customer):
        return []  # no e-invoice for a B2C customer
    problems = []
    peppol_id = (frappe.db.get_value("Customer", customer, "custom_peppol_id") or "").strip()
    if not export and not peppol_id:
        problems.append(("Customer", customer, [_("PEPPOL ID (Participant ID)")]))

    # Same address the adapter sends: the document's, else Customer Primary Address.
    address_name = address_name or frappe.db.get_value("Customer", customer, "customer_primary_address")
    if not address_name:
        problems.append(("Customer", customer, [_("Address")]))
        return problems

    address = frappe.get_doc("Address", address_name)
    if not export and _is_uae(address.country):
        # Buyer TRN / trade licence for a Peppol ID that is not a TIN (the
        # newcom e-invoice wrapper checks the same when the e-invoice is sent).
        identifiers = customer_identifier_missing(
            frappe.get_doc("Customer", customer), peppol_id, commercial=commercial
        )
        if identifiers:
            problems.append(("Customer", customer, identifiers))
    elif commercial and (address.country or "").strip() and not _is_uae(address.country):
        # A Commercial Invoice to a buyer abroad carries its home-country CR.
        identifiers = foreign_commercial_missing(frappe.get_doc("Customer", customer))
        if identifiers:
            problems.append(("Customer", customer, identifiers))
    missing = [label for field, label in get_address_required_fields() if not (address.get(field) or "").strip()]
    if _is_uae(address.country):
        emirate = (address.get("emirate") or "").strip()
        if not emirate:
            missing.append(_("Emirate"))
        elif not emirate_code(emirate):
            missing.append(_("Emirate"))
    elif (address.country or "").strip() and not (
        (address.get("state") or address.get("custom_governorate") or "").strip()
    ):
        # Outside the UAE the e-invoice needs the region instead.
        missing.append(_("State/Province/Area"))
    if missing:
        problems.append(("Address", address.name, missing))
    return problems


def _document_customer(doc):
    """(customer, address) of a selling document, or (None, None)."""
    if doc.doctype == "Quotation":
        if doc.get("quotation_to") != "Customer":
            return None, None  # a Lead or Prospect has no customer record yet
        return doc.get("party_name"), doc.get("customer_address")
    return doc.get("customer"), doc.get("customer_address")


def validate_customer_einvoice_details(doc, method=None):
    """before_submit on Sales Invoice, Quotation and Sales Order: stop the
    document while the customer lacks what its e-invoice needs (27 Nov 2026
    meeting). Only for companies with e-invoicing switched on."""
    if not frappe.db.get_value("Company", doc.company, "custom_einvoice_enabled"):
        return
    customer, problems = document_customer_problems(doc)
    if not problems:
        return
    blocks = "".join(
        "<p><b>{0} {1}</b><br>&bull; {2}</p>".format(
            _(dt), frappe.utils.get_link_to_form(dt, name), "<br>&bull; ".join(labels)
        )
        for dt, name, labels in problems
    )
    if doc.doctype == "Quotation":
        # Quotation: a warning only, so a quote can still be given (22 Dec 2026).
        # Sales Order and Sales Invoice still stop on the same check.
        frappe.msgprint(
            _(
                "This {0} is submitted, but customer {1} is missing details needed for its "
                "e-invoice. Fill these in before the Sales Order, which cannot be submitted "
                "without them:{2}"
            ).format(_(doc.doctype), frappe.bold(customer), blocks),
            title=_("E-Invoice details missing"),
            indicator="orange",
        )
        return
    frappe.throw(
        _(
            "This {0} cannot be submitted because customer {1} is missing details "
            "needed for its e-invoice. Fill these in, then submit again:{2}"
        ).format(_(doc.doctype), frappe.bold(customer), blocks),
        title=_("E-Invoice details missing"),
    )


def document_customer_problems(doc):
    """(customer, problems) for a selling document: what its customer still
    lacks for the e-invoice (see customer_einvoice_problems)."""
    customer, address_name = _document_customer(doc)
    if not customer:
        return None, []
    from einvoice_erpgulf.countries.ae.transaction_types import customer_is_export, is_export

    # Export: the Sales Invoice has Transaction Type Exports (set by the
    # system, transaction_types.set_auto_transaction_types), or (Quotation /
    # Sales Order, which carry no Transaction Types) the Customer has it.
    export = is_export(doc) if doc.doctype == "Sales Invoice" else customer_is_export(customer)
    commercial = False
    if not export:
        try:
            commercial = is_commercial_document(doc)
        except Exception:
            frappe.log_error(title="E-invoice: commercial document check")
    return customer, customer_einvoice_problems(customer, address_name, export=export, commercial=commercial)


def validate_payment_means(doc):
    """Sales Invoice before_submit (via validate_party_address): the Payment
    Means Code must be one the e-invoice can carry (code 30 needs the
    company's IBAN). Only for the Marmin (UAE) adapter's fields."""
    if not doc.meta.has_field("custom_payment_means_code"):
        return
    from einvoice_erpgulf.countries.ae.providers.marmin.adapter import payment_means_problem

    problem = payment_means_problem(doc)
    if problem:
        frappe.throw(problem, title=_("E-Invoice details missing"))


def validate_party_address(doc):
    """Customer (Sales) / Supplier (Purchase) address must have every field
    e-invoicing needs. Lists all missing fields in one message. Sales
    Invoices are checked by validate_customer_einvoice_details instead."""
    if doc.doctype == "Sales Invoice":
        validate_customer_einvoice_details(doc)
        validate_payment_means(doc)
        return
    else:
        party_type, party = "Supplier", doc.supplier
        address_name = doc.get("supplier_address") or frappe.db.get_value(
            "Supplier", party, "supplier_primary_address"
        )

    if not address_name:
        frappe.throw(
            _("No address found for {0} <b>{1}</b>. Please add an address and select it on the invoice.").format(
                party_type, party
            ),
            title=_("Address Required"),
        )

    address = frappe.get_doc("Address", address_name)
    missing = [label for field, label in get_address_required_fields() if not (address.get(field) or "").strip()]
    # A supplier's telephone goes on the purchase e-invoice's seller block.
    if not (address.get("phone") or "").strip():
        missing.append(_("Phone"))

    # Emirate only for UAE addresses
    if (address.country or "").strip().lower() in ("united arab emirates", "uae") and not (
        address.get("emirate") or ""
    ).strip():
        missing.append(_("Emirate"))
    # Outside the UAE the e-invoice needs the region instead (State/Province)
    is_uae = (address.country or "").strip().lower() in ("united arab emirates", "uae")
    if (address.country or "").strip() and not is_uae and not (
        (address.get("state") or address.get("custom_governorate") or "").strip()
    ):
        missing.append(_("State/Province/Area"))

    if missing:
        frappe.throw(
            _("Please fill these fields in {0} Address <b>{1}</b>:<br><br>• {2}").format(
                party_type, address.name, "<br>• ".join(missing)
            ),
            title=_("Address Details Missing"),
        )
  
def success_log(
    title=None,
    document_id=None,
    participant_id=None,
    invoice_number=None,
    reporting_status=None,
    exchange_status=None,
    status=None,
    submit_response=None,
):
    """Create E-Invoice Success Log"""

    try:
        log = frappe.get_doc(
            {
                "doctype": "E-Invoice Success Log",
                "title":  "E-Invoice Submitted Successfully",
                "document_id": document_id,
                "participant_id": participant_id,
                "invoice_number": invoice_number,
                "reporting_status": reporting_status,
                "exchange_status": exchange_status,
                "status": status,
                "submit_response": (
                    frappe.as_json(submit_response)
                    if isinstance(submit_response, (dict, list))
                    else submit_response
                ),
            }
        )

        log.insert(ignore_permissions=True)
        frappe.db.commit()

        return log.name

    except (
        ValueError,
        TypeError,
        KeyError,
        frappe.ValidationError,
    ) as e:
        frappe.log_error(
            title="E-Invoice Success Log Error",
            message=frappe.get_traceback(),
        )

        frappe.throw(_("Error in e-invoice success log: {0}").format(str(e)))