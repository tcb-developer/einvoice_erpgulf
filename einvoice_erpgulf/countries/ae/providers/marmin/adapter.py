"""Marmin AI Software Design LLC adapter."""

import base64
import hmac
import hashlib
import json

import frappe
import requests
from frappe import _
from frappe.utils import flt
from datetime import timedelta
from einvoice_erpgulf.core.base import BaseAdapter
from einvoice_erpgulf.core.codes import country_code_mapping
# Shared PINT-AE helpers and code tables live in providers/pint.py. The
# _marmin_* aliases keep this file's call sites unchanged.
from einvoice_erpgulf.countries.ae.profile import (
    DEFAULT_ENDPOINT_SCHEME,
    UOM_TO_UNECE,
    emirate_code as _marmin_uae_emirate_code,
    transaction_type_flags as _marmin_transaction_type_flags,
    vat_category_code as _marmin_vat_category_code,
)
from einvoice_erpgulf.countries.ae.vat_category import apply_tax_category, default_vat_label
from einvoice_erpgulf.countries.ae.providers.marmin.transaction_details import (
    add_transaction_details as _marmin_add_transaction_details,
)
from einvoice_erpgulf.countries.ae.providers.marmin.document_charges import (
    default_vat_rate as _marmin_default_vat_rate,
    document_charges as _marmin_document_charges,
)


def _marmin_sales_invoice_type_code(doc):
    """Sales Invoice invoice_type_code (credit_note_type_code on a return):
    "380" Tax Invoice, "381" Tax Credit Note, "480" Commercial Invoice, "81"
    Commercial Credit Note.

    Finance (30 Nov 2026): an invoice issued from Jebel Ali (a Free Zone Place of
    Supply or Warehouse in E-Invoice Settings) is a Commercial Invoice, and so is one whose lines are all
    Exempt or Not subject to VAT; a VAT 5% line keeps it a Tax Invoice. The rule
    lives in print_details.is_commercial_invoice, so the e-invoice and the
    printed title always agree (until 01 Dec 2026 only the header VAT Category
    "O - Not subject to VAT" gave 480 / 81)."""
    from einvoice_erpgulf.countries.ae.print_details import is_commercial_invoice

    commercial = is_commercial_invoice(doc)
    if doc.is_return == 1:
        return "81" if commercial else "381"
    return "480" if commercial else "380"


COMMERCIAL_TYPE_CODES = ("480", "81")


def _marmin_commercial_out_of_scope(payload, type_code):
    """Marmin accepts only E or O lines on a Commercial Invoice / Commercial
    Credit Note ("For invoice type code 480, tax category must be one of E or
    O", UAT INV-2026-12595, 01 Dec 2026). A zero-rated (Z) line or document
    charge on such a document is sent as O (not subject to VAT); amounts and
    the 0% rate stay the same."""
    if type_code not in COMMERCIAL_TYPE_CODES:
        return
    categories = [line.get("classified_tax_category") for line in payload.get("document_lines") or []]
    categories += [charge.get("tax_category") for charge in payload.get("charges") or []]
    for category in categories:
        if isinstance(category, dict) and category.get("id") == "Z":
            category["id"] = "O"
            category.pop("tax_exemption_reason_code", None)
            category.pop("tax_exemption_reason", None)


def _marmin_commercial_problems(payload, doc):
    """Submit pre-check: Marmin's rule for a Commercial Invoice / Commercial
    Credit Note (480 / 81): every line and charge E or O with 0% VAT."""
    from einvoice_erpgulf.core import precheck as pc
    from einvoice_erpgulf.core.error_text import humanize_error

    type_code = payload.get("invoice_type_code") or payload.get("credit_note_type_code")
    if type_code not in COMMERCIAL_TYPE_CODES:
        return []
    rule = "For {0} type code {1}, tax category must be one of E or O".format(
        "credit note" if doc.is_return else "invoice", type_code
    )
    items = [row.item_code for row in doc.items]
    problems = []
    for key, path in (("document_lines", "document_lines[{0}]"), ("charges", "charges[{0}]")):
        for index, line in enumerate(payload.get(key) or []):
            category = line.get("classified_tax_category") or line.get("tax_category") or {}
            if not isinstance(category, dict):
                continue
            if category.get("id") not in ("E", "O") or flt(category.get("percent")):
                group = pc.ITEMS if key == "document_lines" else pc.OTHER
                problems.append((group, humanize_error(path.format(index), rule, items)))
    return problems


def _marmin_purchase_invoice_type_code(doc):
    """Purchase Invoice invoice_type_code, same rule purchase_json.py's own
    get_invoice_type_code uses: "361" for a return, else "389"."""
    if doc.is_return == 1:
        return "361"
    return "389"


def _marmin_issue_time(doc):
    """posting_time -> "HH:MM:SS" string."""
    issue_time = doc.posting_time
    if not issue_time:
        return None
    if isinstance(issue_time, timedelta):
        total_seconds = int(issue_time.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    if isinstance(issue_time, str):
        return frappe.utils.get_time(issue_time).strftime("%H:%M:%S")
    return issue_time.strftime("%H:%M:%S")


def _marmin_sales_payment_means(doc):
    """Sales Invoice payment_means, built from this invoice's own Payments
    table -> Mode of Payment -> Accounts"""
    payment_means_list = []

    for pay_row in doc.payments or []:
        if not pay_row.mode_of_payment:
            continue

        mop = frappe.get_doc("Mode of Payment", pay_row.mode_of_payment)
        pm_code = mop.get("custom_payment_means_codes") or ""
        payment_code = ""
        payment_option = ""
        if pm_code and " - " in pm_code:
            payment_code, payment_option = pm_code.split(" - ", 1)
        if not mop.accounts:
            continue

        mop_acc = mop.accounts[0]
        acc = frappe.get_doc("Account", mop_acc.default_account)

        payment_means_entry = {
            "payment_means_code": payment_code,
            "payment_means_code_name": payment_option,
            "payee_financial_account": {
                "id": acc.account_number,
                "id_scheme_id": "IBAN" if acc.account_type == "Bank" else "OTH",
                "name": acc.account_name,
                "financial_institution_branch": {
                    "id": acc.company or ""
                },
            },
        }

        if payment_code in ["48", "55", "57"]:
            payment_means_entry["card_account"] = {
                "primary_account_number_id": "XXXXXXXXXXXX1234",
                "network_id": "VISA",
                "holder_name": doc.customer,
            }

        payment_means_list.append(payment_means_entry)

    return payment_means_list

MARMIN_API_VERSION = "20260507"  # from the 2026-05-07 docs page
# Header names from Marmin's change log (API version 2026-05-07). The old
# names X-Marmin-Signature / X-Marmin-Version stop working on 31 Dec 2026.
MARMIN_SIGNATURE_HEADER = "X-HMAC-Signature"
MARMIN_VERSION_HEADER = "X-API-Version"
MARMIN_PROFILE_EXECUTION_ID_STANDARD = "00000000"
MARMIN_DEFAULT_PAYMENT_MEANS_CODE = "1"
MARMIN_APPROVED_PAYMENT_MEANS_CODES = {"1", "10", "20", "21", "30", "49", "54", "55", "68"}


def marmin_note(text):
    """Marmin accepts only letters, numbers and spaces in note (sandbox, 01 Dec
    2026: "Period: 01-11-2026" was rejected). Other characters become spaces,
    so "Period: 01-11-2026 to 30-11-2026" is sent as "Period 01 11 2026 to 30 11 2026"."""
    import re

    return " ".join(re.sub(r"[^A-Za-z0-9 ]+", " ", text or "").split())


def marmin_registration_id(value):
    """Marmin accepts only letters and numbers in a buyer's legal registration
    number (production, INV-2026-13445, 28 Dec 2026: "buyer identification
    should include only alphanumeric values" for the Bahrain CR "123344 - 1").
    The Customer keeps the number as printed on the certificate, and printed
    documents show it that way; only the e-invoice drops the other characters,
    so "123344 - 1" is sent as "1233441"."""
    import re

    return re.sub(r"[^A-Za-z0-9]+", "", value or "")


def collection_term_payment_means_code(term):
    """Payment Means Code mapped on a Payment Collection Term, or ""."""
    if not term or not frappe.get_meta("Payment Collection Term").has_field("custom_payment_means_code"):
        return ""
    return (frappe.db.get_value("Payment Collection Term", term, "custom_payment_means_code") or "").strip()


def document_payment_means_code(doc):
    """Payment Means Code chosen for this document: the Sales Invoice's own
    Payment Means Code (filled from its Payment Collection Term and editable,
    01 Dec 2026); when empty and the invoice has no Payments rows, the one
    mapped on the Payment Collection Term. "" leaves it to the Payments table."""
    value = (doc.get("custom_payment_means_code") or "").strip()
    if not value and not any(row.get("mode_of_payment") for row in doc.get("payments") or []):
        value = collection_term_payment_means_code(doc.get("custom_payment_collection_terms"))
    return value.partition(" - ")[0].strip()


def company_payee_iban(company):
    return (frappe.db.get_value("Company", company, "custom_payee_iban") or "").replace(" ", "").upper()


def company_payee_account(company):
    """Company > E-Invoicing > Bank Details for Credit Transfer as Marmin's
    payee_financial_account: IBAN, beneficiary name (else the company name)
    and SWIFT code. Marmin keeps the SWIFT only in the flat
    financial_institution_branch_id field (sandbox, 01 Dec 2026)."""
    values = frappe.db.get_value(
        "Company", company, ["company_name", "custom_bank_beneficiary_name", "custom_bank_swift_code"], as_dict=True
    ) or {}
    account = {
        "id": company_payee_iban(company),
        "name": (values.get("custom_bank_beneficiary_name") or values.get("company_name") or "").strip(),
    }
    swift = (values.get("custom_bank_swift_code") or "").replace(" ", "").upper()
    if swift:
        account["financial_institution_branch_id"] = swift
    return account


def payment_means_problem(doc):
    """Why this document's Payment Means Code cannot be sent, or None."""
    code = document_payment_means_code(doc)
    if not code:
        return None
    if code not in MARMIN_APPROVED_PAYMENT_MEANS_CODES or code in ("49", "54", "55"):
        return _("Payment Means Code {0} cannot be sent on the e-invoice. Choose another one.").format(code)
    if code == "30":
        from einvoice_erpgulf.core.validation import missing_company_bank_details

        missing = missing_company_bank_details(doc.company)
        if missing:
            return _(
                "Payment Means Code 30 - Credit transfer prints the company's bank details "
                "and sends them on the e-invoice, but these are empty under Bank Details for "
                "Credit Transfer in the E-Invoicing tab of Company {0}:<br>&bull; {1}<br>Fill "
                "them on the Company, or choose another Payment Means Code on this invoice."
            ).format(frappe.utils.get_link_to_form("Company", doc.company), "<br>&bull; ".join(missing))
    return None


# Seconds to wait for Marmin on a GET (token, document, status logs).
MARMIN_HTTP_TIMEOUT = 60

MARMIN_ENDPOINT_SCHEME_ID_UAE = DEFAULT_ENDPOINT_SCHEME

# Purchase debit note (return Purchase Invoice) = Marmin "self-billed credit
# note". Type code 261 is from Marmin's docs example. The URL path below
# follows the same pattern as sales-credit-notes / purchase-invoices - confirm
# it against Marmin's docs and change only this line if theirs differs.
MARMIN_PURCHASE_CREDIT_NOTE_TYPE_CODE = "261"
MARMIN_PURCHASE_CREDIT_NOTE_PATH = "purchase-credit-notes"
# Marmin refuses "BX" for a box ("Unit code must be valid": sandbox test, and
# production RMA-CN-2026-00433 on 29 Dec 2026); it accepts "XBX" (and H87).
# An E-Invoice Unit Code set on the UOM master overrides this table.
MARMIN_UOM_TO_UNECE_CODE = {**UOM_TO_UNECE, "box": "XBX"}


class MarminAdapter(BaseAdapter):

    DOCUMENT_FETCH_RETRY_ATTEMPTS = 3
    DOCUMENT_FETCH_RETRY_DELAY_SECONDS = 5

    # ---- auth ----
    def get_auth_headers(self, extra=None):
        headers = dict(extra or {})
        headers["Authorization"] = f"Bearer {self.get_valid_token()}"
        headers[MARMIN_VERSION_HEADER] = MARMIN_API_VERSION
        return headers

    def _fetch_token(self):
        settings = self.settings
        base_url = self.get_base_url()
        client_id = settings.client_id
        client_secret = settings.get_password("client_secret")

        if not base_url or not client_id or not client_secret:
            frappe.throw(
                _("Please enter Base URL, Client ID and Client Secret on E-Invoice Provider Settings.")
            )

        # HMAC-SHA256(key=client_secret, message=client_id), base64-encoded -
        # exactly the signature Marmin's token endpoint expects in
        # X-HMAC-Signature.
        signature = base64.b64encode(
            hmac.new(
                client_secret.encode("utf-8"),
                client_id.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("utf-8")

        url = f"{base_url}/auth/token"
        headers = {
            MARMIN_SIGNATURE_HEADER: signature,
            MARMIN_VERSION_HEADER: MARMIN_API_VERSION,
        }

        response = requests.get(url, params={"client_id": client_id}, headers=headers, timeout=MARMIN_HTTP_TIMEOUT)

        if not response.ok:
            frappe.throw(
                _("Marmin token request failed ({0}): {1}").format(
                    response.status_code, response.text
                )
            )

        try:
            response_json = response.json()
        except Exception:
            frappe.throw(_("Marmin token response wasn't JSON: {0}").format(response.text))

        access_token = (
            response_json.get("access_token")
            or response_json.get("token")
            or response_json.get("data", {}).get("access_token")
        )

        if not access_token:
            frappe.throw(
                _("Access token not found in Marmin token response: {0}").format(response_json)
            )
        expires_in = response_json.get("expires_in") or response_json.get("data", {}).get(
            "expires_in"
        )
        if isinstance(expires_in, (int, float)) and expires_in > 0:
            self.set_cached_token(access_token, expires_in_sec=int(expires_in))
        else:
            self.set_cached_token(access_token)

        return access_token

    def verify_auth(self):
        """Marmin has no dedicated verify endpoint; a successful signed token
        request is the verification. Always fetches a fresh token so a stale
        cached one cannot mask bad credentials."""
        from frappe.utils import now_datetime

        try:
            token = self._fetch_token()
        except Exception as e:
            self.settings.db_set("last_test_status", "Failed")
            self.settings.db_set("last_test_on", now_datetime())
            frappe.db.commit()  # nosemgrep: frappe-manual-commit
            raise e

        self.settings.db_set("last_test_status", "Passed")
        self.settings.db_set("last_test_on", now_datetime())
        frappe.db.commit()  # nosemgrep: frappe-manual-commit
        return {
            "status": "success",
            "response": {
                "message": "Token obtained from Marmin; credentials are valid.",
                "token_preview": f"{token[:6]}…{token[-4:]}" if token and len(token) > 12 else "ok",
                "expires_at": str(self.get_token_expiry() or ""),
            },
        }

    # ---- not yet backed by a verified docs page ----

    def get_participant_details(self):
        """GET /api/business-profiles/{profileId}"""
        settings = self.settings
        business_profile_id = settings.participant_id
        if not business_profile_id:
            frappe.throw(
                _(
                    "Business Profile ID (stored in Participant ID) is missing on "
                    "E-Invoice Provider Settings"
                )
            )

        base_url = self.get_base_url()
        url = f"{base_url}/api/business-profiles/{business_profile_id}"
        headers = self.get_auth_headers()

        response = requests.get(url, headers=headers, timeout=MARMIN_HTTP_TIMEOUT)
        if response.status_code == 200:
            return {"status": "success", "response": response.json()}

        frappe.throw(_("Marmin API Error: {0}").format(response.text))

    def lookup_peppol_id(self, peppol_id):
        frappe.throw(_("Marmin PEPPOL lookup isn't implemented yet - no docs page for it."))

    def update_participant(self, company_doc):
        frappe.throw(_("Marmin participant update isn't implemented yet - no docs page for it."))

    def _document_resource_path(self, doc):
        """"sales-invoices", "sales-credit-notes", or purchas invoice"""
        if doc.doctype == "Journal Entry":
            return "sales-credit-notes"  # a Credit Note Journal Entry is sent as a credit note
        if doc.doctype == "Purchase Invoice":
            return MARMIN_PURCHASE_CREDIT_NOTE_PATH if doc.is_return else "purchase-invoices"
        return "sales-credit-notes" if doc.is_return else "sales-invoices"

    def get_document_status(self, doctype, doc):
        """GET /api/sales-invoices/{id}/peppol-status-logs """
        if not doc.custom_submit_response:
            frappe.throw(_("Submit response not found in Invoice"))

        response_data = json.loads(doc.custom_submit_response)
        document_id = response_data.get("id") or response_data.get("data", {}).get("id")
        if not document_id:
            frappe.throw(_("Marmin invoice id not found in submit response"))

        base_url = self.get_base_url()
        resource = self._document_resource_path(doc)
        url = f"{base_url}/api/{resource}/{document_id}/peppol-status-logs"
        headers = self.get_auth_headers()

        response = requests.get(url, headers=headers, timeout=MARMIN_HTTP_TIMEOUT)
        try:
            body = response.json()
        except Exception:
            body = response.text

        result = {"http_status": response.status_code, "response": body}

        derived = self.resolve_reporting_status(resource, document_id, body)
        if derived:
            result["reporting_status"] = derived

        return result

    def _get_document(self, resource, document_id):
        """GET /api/{resource}/{id}: (http status, body dict or None)."""
        url = f"{self.get_base_url()}/api/{resource}/{document_id}"
        response = requests.get(url, headers=self.get_auth_headers(), timeout=MARMIN_HTTP_TIMEOUT)
        try:
            body = response.json()
        except Exception:
            body = None
        return response.status_code, body if isinstance(body, dict) else None

    @staticmethod
    def _live_state(document_id, body):
        peppol = (body.get("meta_info") or {}).get("peppol_status") or {}
        return {
            "id": body.get("id") or document_id,
            "document_status": body.get("document_status"),
            "overall_status": peppol.get("overall_status"),
            "participant_status": peppol.get("participant_status"),
            "fta_status": peppol.get("fta_status"),
        }

    def get_live_state(self, doc, document_number=None):
        """Marmin's current e-invoice for this document: the ACTIVE document
        for its number, with document_status and Peppol overall_status.
        When the stored Document ID is OBSOLETE (sent again outside ERPNext),
        the ACTIVE one is looked up by document number. None when Marmin
        has no readable document."""
        resource = self._document_resource_path(doc)
        document_id = (doc.get("custom_document_id") or "").strip()
        if document_id:
            status_code, body = self._get_document(resource, document_id)
            if status_code == 200 and body:
                state = self._live_state(document_id, body)
                if (state["document_status"] or "").upper() != "OBSOLETE":
                    return state

        url = f"{self.get_base_url()}/api/{resource}"
        response = requests.get(
            url,
            headers=self.get_auth_headers(),
            params={"document_number": document_number or doc.name, "size": 50},
            timeout=MARMIN_HTTP_TIMEOUT,
        )
        try:
            items = (response.json() or {}).get("content") or []
        except Exception:
            items = []
        for item in items:
            item_id = item.get("id")
            if not item_id or item.get("document_number") != (document_number or doc.name):
                continue
            status_code, body = self._get_document(resource, item_id)
            if status_code == 200 and body:
                state = self._live_state(item_id, body)
                if (state["document_status"] or "").upper() != "OBSOLETE":
                    return state
        return None

    def fetch_peppol_status(self, resource, document_id):
        """API 6 (GET /api/{resource}/{id}): Marmin's own verdict,
        meta_info.peppol_status = {overall_status, fta_status,
        participant_status, ...}, or None when it cannot be read."""
        try:
            response = requests.get(
                f"{self.get_base_url()}/api/{resource}/{document_id}",
                headers=self.get_auth_headers(),
                timeout=MARMIN_HTTP_TIMEOUT,
            )
            if response.status_code != 200:
                return None
            body = response.json()
        except Exception:
            return None
        status = ((body or {}).get("meta_info") or {}).get("peppol_status") if isinstance(body, dict) else None
        return status if isinstance(status, dict) else None

    @staticmethod
    def _reporting_status_from_peppol_status(peppol_status):
        """Marmin's overall / FTA status -> reporting status, or None when it
        says nothing final yet that the status log could not say better.
        REJECTED covers a buyer delivery failure: Marmin then withdraws the
        tax data from the FTA (INV-2026-13357, 22 Dec 2026)."""
        if not isinstance(peppol_status, dict):
            return None
        overall = (peppol_status.get("overall_status") or "").strip().upper()
        fta = (peppol_status.get("fta_status") or "").strip().upper()
        if overall == "REJECTED" or fta == "REJECTED":
            return "rejected"
        if overall == "VALIDATION_FAILED":
            return "failed"
        if overall == "APPROVED" and fta == "APPROVED":
            return "reported"
        if overall in ("APPROVED", "PENDING"):
            return "pending"
        return None

    def resolve_reporting_status(self, resource, document_id, status_logs):
        """Reporting status of one document: Marmin's own verdict (API 6)
        first, else read from the peppol-status-logs."""
        status = self._reporting_status_from_peppol_status(self.fetch_peppol_status(resource, document_id))
        if status:
            return status
        if isinstance(status_logs, list):
            return self._reporting_status_from_status_logs(status_logs)
        return None

    @staticmethod
    def _reporting_status_from_status_logs(events):
        """Best-effort derivation of a reporting_status from Marmin's
        peppol-status-logs event list (used when API 6 cannot be read).

        A failed delivery to the buyer (C3) is not a failure on its own: the
        FTA may still hold the invoice. Marmin then withdraws the tax data
        ("Withdraw TDD to C5"), which makes it rejected; until then it is
        pending, never final."""
        if not isinstance(events, list) or not events:
            return None
        try:
            events = sorted(events, key=lambda e: e.get("timestamp") or 0)
        except Exception:
            pass

        texts = [
            f"{e.get('event') or ''} {e.get('message') or ''}".lower()
            for e in events
            if isinstance(e, dict)
        ]
        if any("withdraw" in t and "c5" in t for t in texts):
            return "rejected"
        buyer_delivery_failed = [t for t in texts if "c3" in t and any(
            k in t for k in ("fail", "error")
        )]
        haystack = " ".join(t for t in texts if t not in buyer_delivery_failed)

        if any(k in haystack for k in ("fail", "reject", "error", "invalid")):
            return "failed"
        if buyer_delivery_failed:
            return "pending"

        # Confirmed case: the FTA (C5) sent back a Message Level Status.
        if "mls_received_from_c5" in haystack or "received mls from c5" in haystack:
            return "reported"

    
        if "to_c5" in haystack or "to c5" in haystack:
            return "pending"

        return "not reported"

    def get_document_xml(self, doctype, doc):
        """GET /api/sales-invoices/{id}/xml - confirmed docs page """
        if not doc.custom_submit_response:
            frappe.throw(_("Submit response not found in Invoice"))

        response_data = json.loads(doc.custom_submit_response)
        document_id = response_data.get("id") or response_data.get("data", {}).get("id")
        if not document_id:
            frappe.throw(_("Marmin invoice id not found in submit response"))

        base_url = self.get_base_url()
        resource = self._document_resource_path(doc)
        url = f"{base_url}/api/{resource}/{document_id}/xml"
        headers = self.get_auth_headers()

        response = requests.get(url, headers=headers, timeout=MARMIN_HTTP_TIMEOUT)
        if response.status_code == 200:
            return response.text

        frappe.throw(_("Marmin API Error: {0}").format(response.text))

    def get_document_pdf(self, doctype, doc):
        """GET /api/sales-invoices/{id}/download-pdf """
        if not doc.custom_submit_response:
            frappe.throw(_("Submit response not found in Invoice"))

        response_data = json.loads(doc.custom_submit_response)
        document_id = response_data.get("id") or response_data.get("data", {}).get("id")
        if not document_id:
            frappe.throw(_("Marmin invoice id not found in submit response"))

        base_url = self.get_base_url()
        resource = self._document_resource_path(doc)
        url = f"{base_url}/api/{resource}/{document_id}/download-pdf"
        headers = self.get_auth_headers()

        response = requests.get(url, headers=headers, timeout=MARMIN_HTTP_TIMEOUT)
        if response.status_code == 200:
            return response.content

        frappe.throw(_("Marmin API Error: {0}").format(response.text))

   
    @staticmethod
    def _webhook_not_an_api_message():
        return _(
        "Marmin doesn't have a webhook subscription API - it's configured only "
        "in the Marmin Web Application (Developer Dashboard > Webhooks tab), "
        "gated by an OTP sent to your email. To set it up: paste this row's "
        "Webhook URL into that dashboard as the endpoint, then Reveal/Regenerate "
        "the Webhook Signing Secret there and paste it into this row's Webhook "
        "Secret field. There's nothing to click here for that - Subscribe "
        "Webhook / Get Subscription / Webhook Logs only exist for providers "
        "(like Flick) that expose an actual API for it."
        )

    def register_webhook(self):
        frappe.throw(self._webhook_not_an_api_message())

    def get_subscription(self):
        frappe.throw(self._webhook_not_an_api_message())

    def get_webhook_deliveries(self):
        frappe.throw(self._webhook_not_an_api_message())

    def get_webhook_listener_url(self):
        """The URL to paste into Marmin's Developer Dashboard > Webhooks"""
        return frappe.utils.get_url(
            "/api/method/einvoice_erpgulf.countries.ae.providers.marmin.adapter.marmin_webhook_listener"
        )

    # ---- invoices: the one thing we do have real docs for ----
    def submit_invoice(self, doctype, doc, json_data=None):
        """POST /api/sales-invoices/{business_profile_id}"""
        if doctype == "Purchase Invoice":
            if doc.is_return:
                return self._submit_purchase_credit_note(doc)
            return self._submit_purchase_invoice(doc)
        if doctype != "Sales Invoice":
            frappe.throw(
                _("Marmin adapter only supports Sales Invoice and Purchase Invoice submission so far.")
            )
        if doc.is_return:
            return self._submit_credit_note(doc)

        settings = self.settings
        business_profile_id = settings.participant_id
        if not business_profile_id:
            frappe.throw(
                _(
                    "Business Profile ID (stored in Participant ID) is missing on "
                    "E-Invoice Provider Settings"
                )
            )

        base_url = self.get_base_url()
        url = f"{base_url}/api/sales-invoices/{business_profile_id}"
        headers = self.get_auth_headers({"Content-Type": "application/json"})

        payload = self._build_invoice_payload(doc)

        
        self.save_outgoing_payload(doc, payload)

        response = requests.post(url, headers=headers, json=payload, timeout=120)

        try:
            response_data = response.json()
        except Exception:
            response_data = response.text

        return response.status_code, response_data

    def einvoice_problems(self, doc, reported_groups=()):
        """Submit-time dry run of the Sales Invoice / credit note payload,
        built exactly as it would be sent but never sent. Each part is built
        on its own so every problem is listed; parts already reported by the
        common checks (customer, Payment Means) are left out here."""
        from einvoice_erpgulf.core import precheck as pc

        if doc.doctype != "Sales Invoice":
            return []
        problems = []
        if not self.settings.participant_id:
            problems.append((pc.SETUP, _(
                "Business Profile ID (stored in Participant ID) is missing on E-Invoice Provider Settings {0}"
            ).format(self.settings.name)))

        stubbed = set()
        parts = (
            (pc.SELLER, "_build_accounting_supplier_party"),
            (pc.CUSTOMER, "_build_accounting_customer_party"),
            (pc.PAYMENT, "_build_payment_means"),
        )
        for group, method in parts:
            if group in reported_groups:
                stubbed.add(method)
                continue
            _value, message = pc.capture(getattr(self, method), doc)
            if message:
                problems.append((group, message))
                stubbed.add(method)

        defaults, message = pc.capture(
            lambda: (default_vat_label(doc), _marmin_default_vat_rate(doc), doc.custom_vat_exemption_reason_code)
        )
        if message:
            problems.append((pc.OTHER, message))
            return problems
        for item in doc.items:
            _value, message = pc.capture(self._build_invoice_line, item, *defaults)
            if message:
                problems.append((pc.ITEMS, _("Row {0} ({1}): {2}").format(item.idx, item.item_code, message)))
                stubbed.add("_build_invoice_line")

        # The rest of the payload (charges, tax category, transaction details,
        # credit note reference), with the parts that failed above stubbed out
        # so their problem is not listed twice.
        if "_build_invoice_line" in stubbed:
            return problems  # the document-level steps need valid lines
        build = self._build_credit_note_payload if doc.is_return else self._build_invoice_payload
        for method in stubbed:
            setattr(self, method, lambda *args, **kwargs: {})
        try:
            # With stubs, an unexpected error only means a stubbed part was
            # needed further on: nothing more to learn, nothing to log.
            payload, message = pc.capture(build, doc, log_errors=not stubbed)
        finally:
            for method in stubbed:
                self.__dict__.pop(method, None)
        # With Transaction Type details already listed, a failed build is most
        # likely the same gap (e.g. no delivery address): do not list it twice.
        if message and pc.TRANSACTION not in reported_groups:
            problems.append((pc.OTHER, message))
        if payload:
            problems += _marmin_commercial_problems(payload, doc)
        return problems

    def existing_document_id_from_response(self, status_code, response_data):
        """Marmin answers a repeated document number with 409 and the id it
        already has: {"errors": {"document_number": "... already exists.",
        "uuid": "<id>"}}."""
        if status_code != 409 or not isinstance(response_data, dict):
            return None
        errors = response_data.get("errors")
        errors = errors if isinstance(errors, dict) else {}
        message = str(errors.get("document_number") or "").lower()
        uuid = errors.get("uuid") or response_data.get("uuid")
        if uuid and "already exists" in message:
            return str(uuid)
        return None

    def _build_invoice_payload(self, doc):
        """Maps a Sales Invoice to Marmin's flat JSON shape"""
        default_vat_category = default_vat_label(doc)
        default_vat_rate = _marmin_default_vat_rate(doc)
        default_exemption_label = doc.custom_vat_exemption_reason_code

        payload = {
            # Invoice Transaction Type Code on the Sales Invoice; blank sends
            # 00000000 (normal sale).
            "profile_execution_id": _marmin_transaction_type_flags(doc),
            "document_number": doc.name,
            "issue_date": str(doc.posting_date),
            "issue_time": _marmin_issue_time(doc),
            "invoice_type_code": _marmin_sales_invoice_type_code(doc),
            "due_date": str(doc.due_date) if doc.due_date else str(doc.posting_date),
            "document_currency_code": doc.currency,
            "accounting_supplier_party": self._build_accounting_supplier_party(doc),
            "accounting_customer_party": self._build_accounting_customer_party(doc),
            "payment_means": self._build_payment_means(doc),
            "document_lines": [
                self._build_invoice_line(
                    item, default_vat_category, default_vat_rate, default_exemption_label
                )
                for item in doc.items
            ],
        }
        self._add_document_charges(payload, doc, default_vat_category, default_exemption_label)
        apply_tax_category(payload, doc)
        _marmin_commercial_out_of_scope(payload, payload["invoice_type_code"])
        _marmin_add_transaction_details(payload, doc)
        return payload

    def _add_document_charges(self, payload, doc, default_vat_category, default_exemption_label):
        """Freight and similar rows of the Taxes table, as document level
        charges (see document_charges.py). Nothing is added when there are none."""
        default_code = _marmin_vat_category_code(default_vat_category) if default_vat_category else "S"
        charges = _marmin_document_charges(doc, default_code, default_exemption_label)
        if charges:
            payload["charges"] = charges

    def _submit_credit_note(self, doc):
        """POST /api/sales-credit-notes/{business_profile_id"""
        settings = self.settings
        business_profile_id = settings.participant_id
        if not business_profile_id:
            frappe.throw(
                _(
                    "Business Profile ID (stored in Participant ID) is missing on "
                    "E-Invoice Provider Settings"
                )
            )

        base_url = self.get_base_url()
        url = f"{base_url}/api/sales-credit-notes/{business_profile_id}"
        headers = self.get_auth_headers({"Content-Type": "application/json"})

        payload = self._build_credit_note_payload(doc)

        self.save_outgoing_payload(doc, payload)

        response = requests.post(url, headers=headers, json=payload, timeout=120)

        try:
            response_data = response.json()
        except Exception:
            response_data = response.text

        return response.status_code, response_data

    def _build_credit_note_payload(self, doc):
        """Maps a return Sales Invoice to Marmin's credit note """
        default_vat_category = default_vat_label(doc)
        default_vat_rate = _marmin_default_vat_rate(doc)
        default_exemption_label = doc.custom_vat_exemption_reason_code

        payload = {
            # Invoice Transaction Type Code on the Sales Invoice; blank sends
            # 00000000 (normal sale).
            "profile_execution_id": _marmin_transaction_type_flags(doc),
            "issue_date": str(doc.posting_date),
            "issue_time": _marmin_issue_time(doc),
            "credit_note_type_code": _marmin_sales_invoice_type_code(doc),
            "document_currency_code": doc.currency,
            "due_date": str(doc.due_date) if doc.due_date else str(doc.posting_date),
            "accounting_supplier_party": self._build_accounting_supplier_party(doc),
            "accounting_customer_party": self._build_accounting_customer_party(doc),
            "payment_means": self._build_payment_means(doc),
            "document_lines": [
                self._build_invoice_line(
                    item, default_vat_category, default_vat_rate, default_exemption_label
                )
                for item in doc.items
            ],
        }

        from einvoice_erpgulf.countries.ae.providers.marmin.credit_note_reference import (
            GOODS_RETURNED_REASON,
            goods_returned,
            original_invoice_references,
        )

        # Marmin requires a reason. The one chosen on the credit note wins;
        # left empty on a return of goods, it is "goods returned" (DL8.61.1.D).
        reason_code = (doc.custom_credit_note_reason_code or "").partition("-")[0].strip()
        if not reason_code and goods_returned(doc):
            reason_code = GOODS_RETURNED_REASON
        if reason_code:
            payload["discrepancy_response"] = reason_code

        self._add_document_charges(payload, doc, default_vat_category, default_exemption_label)
        apply_tax_category(payload, doc)
        _marmin_commercial_out_of_scope(payload, payload["credit_note_type_code"])
        _marmin_add_transaction_details(payload, doc)

        # ERPNext keeps return quantities negative; Marmin wants them positive.
        for line in payload["document_lines"]:
            if isinstance(line.get("quantity"), (int, float)):
                line["quantity"] = abs(line["quantity"])

        # Like an invoice, a credit note is sent under its own number (it must
        # be unique at Marmin). The invoice(s) it corrects go in
        # billing_reference as number + date; their Marmin Document ID is not
        # needed, so invoices from before go-live can be referenced too.
        payload["document_number"] = doc.name

        # Credit Note Journal Entry: its User Remark (e.g. the period covered).
        note = marmin_note(doc.flags.get("einvoice_note"))
        if note:
            payload["note"] = note

        references = original_invoice_references(doc)
        if references:
            payload["billing_reference"] = references
        elif reason_code != "VD":
            frappe.throw(
                _(
                    "Credit note {0}: the original Sales Invoice could not be found. "
                    "Marmin needs the number of the invoice being corrected. Set Return "
                    "Against, or create the credit note from the Return Delivery Note or "
                    "Sales Return Request of an invoice; for a Sales Return Request, fill "
                    "its Invoice No (or SRR Invoice No on this credit note). Only reason "
                    "VD (volume discount) can go without it."
                ).format(doc.name),
                title=_("Original invoice not found"),
            )

        return payload

    def _submit_purchase_invoice(self, doc):
        """POST /api/purchase-invoices/{business_profile_id}"""
        settings = self.settings
        business_profile_id = settings.participant_id
        if not business_profile_id:
            frappe.throw(
                _(
                    "Business Profile ID (stored in Participant ID) is missing on "
                    "E-Invoice Provider Settings"
                )
            )

        base_url = self.get_base_url()
        url = f"{base_url}/api/purchase-invoices/{business_profile_id}"
        headers = self.get_auth_headers({"Content-Type": "application/json"})

        payload = self._build_purchase_invoice_payload(doc)

        self.save_outgoing_payload(doc, payload)

        response = requests.post(url, headers=headers, json=payload, timeout=120)

        try:
            response_data = response.json()
        except Exception:
            response_data = response.text

        return response.status_code, response_data

    def _build_purchase_invoice_payload(self, doc):
        """Maps a Purchase Invoice to Marmin's flat JSON shape, per the real
        curl + full example JSON pasted from their purchase-invoices docs
        page. Reuses the same building blocks the Sales Invoice/credit note
        payloads already use """
        default_vat_category = doc.custom_vat_category
        default_vat_rate = doc.taxes[0].rate if doc.taxes else 0
        default_exemption_label = doc.custom_vat_exemption_reason_code

        supplier_doc = frappe.get_doc("Supplier", doc.supplier)
        company_doc = frappe.get_doc("Company", doc.company)

        payload = {
            "profile_execution_id": MARMIN_PROFILE_EXECUTION_ID_STANDARD,
            "document_number": doc.name,
            "issue_date": str(doc.posting_date),
            "issue_time": _marmin_issue_time(doc),
            "invoice_type_code": _marmin_purchase_invoice_type_code(doc),
            "due_date": str(doc.due_date) if doc.due_date else str(doc.posting_date),
            "document_currency_code": doc.currency,
            "accounting_supplier_party": self._build_purchase_supplier_party(doc),
           
            "accounting_customer_party": self._build_accounting_supplier_party(doc, as_customer=True),
            "payment_means": self._build_purchase_payment_means(doc),
            "document_lines": [
                self._build_invoice_line(
                    item, default_vat_category, default_vat_rate, default_exemption_label
                )
                for item in doc.items
            ],
        }
        if company_doc.tax_id:
            payload["buyer_customer_party"] = {"id": company_doc.tax_id}
        if supplier_doc.tax_id:
            payload["seller_supplier_party"] = {"id": supplier_doc.tax_id}

        return payload

    def _submit_purchase_credit_note(self, doc):
        """POST /api/purchase-credit-notes/{business_profile_id} - a return
        Purchase Invoice (debit note), sent as Marmin's self-billed credit note."""
        settings = self.settings
        business_profile_id = settings.participant_id
        if not business_profile_id:
            frappe.throw(
                _(
                    "Business Profile ID (stored in Participant ID) is missing on "
                    "E-Invoice Provider Settings"
                )
            )

        base_url = self.get_base_url()
        url = f"{base_url}/api/{MARMIN_PURCHASE_CREDIT_NOTE_PATH}/{business_profile_id}"
        headers = self.get_auth_headers({"Content-Type": "application/json"})

        payload = self._build_purchase_credit_note_payload(doc)

        self.save_outgoing_payload(doc, payload)

        response = requests.post(url, headers=headers, json=payload, timeout=120)

        try:
            response_data = response.json()
        except Exception:
            response_data = response.text

        return response.status_code, response_data

    def _build_purchase_credit_note_payload(self, doc):
        """Maps a return Purchase Invoice to Marmin's self-billed credit note,
        per Marmin's docs example: credit_note_type_code 261, the original
        purchase invoice in billing_reference, the reason code in
        discrepancy_response and its text in reason."""
        if not doc.return_against:
            frappe.throw(
                _(
                    "This debit note has no Return Against purchase invoice set - "
                    "Marmin requires the original invoice in billing_reference."
                )
            )

        raw_reason = (doc.get("custom_credit_note_reason_code") or "").strip()
        if not raw_reason:
            frappe.throw(
                _("Please select a Credit Note Reason Code on this debit note before submitting.")
            )
        reason_code, _sep, reason_text = raw_reason.partition("-")

        default_vat_category = doc.custom_vat_category
        default_vat_rate = doc.taxes[0].rate if doc.taxes else 0
        default_exemption_label = doc.custom_vat_exemption_reason_code

        supplier_doc = frappe.get_doc("Supplier", doc.supplier)
        company_doc = frappe.get_doc("Company", doc.company)
        original_invoice = frappe.get_doc("Purchase Invoice", doc.return_against)

        payload = {
            "profile_execution_id": MARMIN_PROFILE_EXECUTION_ID_STANDARD,
            "document_number": doc.name,
            "issue_date": str(doc.posting_date),
            "issue_time": _marmin_issue_time(doc),
            "credit_note_type_code": MARMIN_PURCHASE_CREDIT_NOTE_TYPE_CODE,
            "document_currency_code": doc.currency,
            "accounting_supplier_party": self._build_purchase_supplier_party(doc),
            "accounting_customer_party": self._build_accounting_supplier_party(doc, as_customer=True),
            "billing_reference": [
                {
                    "id": original_invoice.name,
                    "issue_date": str(original_invoice.posting_date),
                }
            ],
            "discrepancy_response": reason_code.strip(),
            "reason": (reason_text or reason_code).strip(),
            "payment_means": self._build_purchase_payment_means(doc),
            "document_lines": [
                self._build_invoice_line(
                    item, default_vat_category, default_vat_rate, default_exemption_label
                )
                for item in doc.items
            ],
        }
        if company_doc.tax_id:
            payload["buyer_customer_party"] = {"id": company_doc.tax_id}
        if supplier_doc.tax_id:
            payload["seller_supplier_party"] = {"id": supplier_doc.tax_id}

        return payload

    def _build_purchase_supplier_party(self, doc):
        """Seller party block for a Purchase Invoice """
        supplier_doc = frappe.get_doc("Supplier", doc.supplier)

        address_data = None
        if doc.supplier_address:
            address_data = frappe.get_doc("Address", doc.supplier_address)
        elif supplier_doc.supplier_primary_address:
            address_data = frappe.get_doc("Address", supplier_doc.supplier_primary_address)
        if not address_data:
            frappe.throw(_("Supplier address not found for {0}").format(doc.supplier))

        country_dict = country_code_mapping()
        country_code = "AE"
        if address_data.country and address_data.country.lower() in country_dict:
            country_code = country_dict[address_data.country.lower()]

        country_subentity = _marmin_uae_emirate_code(address_data.emirate)
        if country_code == "AE" and not country_subentity:
            frappe.throw(
                _(
                    "Supplier {0}'s address needs a recognised UAE emirate (Abu Dhabi, "
                    "Dubai, Sharjah, Ajman, Umm Al Quwain, Ras Al Khaimah or Fujairah) - "
                    "Marmin requires this for the supplier's postal address."
                ).format(doc.supplier)
            )

        endpoint_id = supplier_doc.custom_peppol_id
        if not endpoint_id:
            frappe.throw(
                _(
                    "Supplier {0} has no PEPPOL ID (Participant ID) set - Marmin "
                    "requires one on accounting_supplier_party.endpoint_id for every "
                    "purchase invoice. Set it on the Supplier the same way it's already "
                    "set for Customers."
                ).format(doc.supplier)
            )

        party = {
            "name": supplier_doc.supplier_name,
            "party_name": supplier_doc.supplier_name,
            "endpoint_id": endpoint_id,
            "endpoint_scheme_id": MARMIN_ENDPOINT_SCHEME_ID_UAE,
            "email": address_data.email_id,
            "telephone": address_data.phone,
            "postal_address": {
                "street_name": address_data.address_line1,
                "additional_street_name": address_data.address_line2,
                "city_name": address_data.city,
                "postal_zone": address_data.pincode,
                "country_subentity": country_subentity,
                "country": address_data.country or "United Arab Emirates",
                "country_code": country_code,
            },
        }

        if supplier_doc.tax_id:
            
            party["party_tax_scheme"] = {
                "company_id": supplier_doc.tax_id,
                "tax_scheme": "VAT",
            }

        
        registration_type = supplier_doc.custom_legal_registration_identifier_type
        if registration_type == "Commercial/Trade license":
            if not supplier_doc.custom_trade_license_number:
                frappe.throw(
                    _(
                        "Supplier {0}'s Legal Registration Identifier Type is "
                        "'Commercial/Trade license' but Trade License Number is "
                        "empty - Marmin requires both together."
                    ).format(doc.supplier)
                )
            if not supplier_doc.custom_legal_registration_authority:
                frappe.throw(
                    _(
                        "Supplier {0}'s Legal Registration Identifier Type is "
                        "'Commercial/Trade license' but Legal Registration Authority "
                        "(the issuing government body, e.g. 'Dubai Department of "
                        "Economy and Tourism') is empty - Marmin requires an "
                        "authority_name whenever a Trade License number is sent."
                    ).format(doc.supplier)
                )
            party["scheme_agency_id"] = "TL"
            party["company_id"] = supplier_doc.custom_trade_license_number
            party["authority_name"] = supplier_doc.custom_legal_registration_authority
        elif registration_type:
            
            pass

        # The supplier's own Marmin Business Profile ID - only if this
        # supplier is also on Marmin (Supplier > Marmin Profile ID).
        if supplier_doc.get("custom_marmin_profile_id"):
            party["profile_id"] = supplier_doc.custom_marmin_profile_id

        return party

    def _build_purchase_payment_means(self, doc):
        """Purchase Invoice has no Payments child table the way Sales
        Invoice does (that's a POS-only table) - purchase_json.py's own
        PEPPOL builder reads a single flat custom_payment_means_codes field
        straight off the Purchase Invoice doc instead, so this mirrors that
        same source rather than trying to reuse _build_payment_means's
        Payments-table walk, which doesn't apply here."""
        raw_value = (doc.get("custom_payment_means_codes") or "").strip()
        payment_code, _sep, _name = raw_value.partition(" - ")
        payment_code = payment_code.strip() or MARMIN_DEFAULT_PAYMENT_MEANS_CODE

        if payment_code not in MARMIN_APPROVED_PAYMENT_MEANS_CODES:
            frappe.throw(
                _(
                    "This invoice's payment means code '{0}' isn't one Marmin "
                    "accepts ({1}). Update Payment Means Code to a supported one."
                ).format(
                    payment_code,
                    ", ".join(sorted(MARMIN_APPROVED_PAYMENT_MEANS_CODES)),
                )
            )

        if payment_code in ("30", "54", "55", "49"):
            frappe.throw(
                _(
                    "This invoice's payment means code {0} needs additional details "
                    "(a supplier bank account, card, or mandate) this adapter doesn't "
                    "build for Purchase Invoice yet - use payment means code 1 "
                    "(Instrument not defined) or 10 (Cash) for now, or ask to have "
                    "this filled in."
                ).format(payment_code)
            )

        return [{"payment_means_code": payment_code}]

    def _build_payment_means(self, doc):
        """Build payment_means: the document's Payment Means Code (Sales
        Invoice field, else Company default), else the Payments table."""
        code = document_payment_means_code(doc)
        if code:
            problem = payment_means_problem(doc)
            if problem:
                frappe.throw(problem, title=_("E-Invoice"))
            entry = {"payment_means_code": code}
            if code == "30":
                entry["payee_financial_account"] = company_payee_account(doc.company)
            return [entry]

        entries = []

        for pm in _marmin_sales_payment_means(doc):
            payment_code = (pm.get("payment_means_code") or "").strip()
            if not payment_code:
                continue

            if payment_code not in MARMIN_APPROVED_PAYMENT_MEANS_CODES:
                frappe.throw(
                    _(
                        "This invoice's payment means code '{0}' isn't one Marmin "
                        "accepts ({1}). Update the Mode of Payment's Payment Means "
                        "Code to a supported one."
                    ).format(
                        payment_code,
                        ", ".join(sorted(MARMIN_APPROVED_PAYMENT_MEANS_CODES)),
                    )
                )

            entry = {"payment_means_code": payment_code}

            if payment_code == "30":
                payee_account = pm.get("payee_financial_account") or {}
                if not payee_account.get("id"):
                    frappe.throw(
                        _(
                            "This invoice's Mode of Payment needs a bank Account under "
                            "its Accounts table - Marmin requires payee_financial_account "
                            "for payment means code 30."
                        )
                    )
                entry["payee_financial_account"] = {
                    "id": payee_account.get("id"),
                    "name": payee_account.get("name"),
                }
            elif payment_code in ("54", "55", "49"):
                
                frappe.throw(
                    _(
                        "This invoice's Mode of Payment uses payment means code {0}, "
                        "which needs card_account or payment_mandate details this "
                        "adapter doesn't build yet - use a bank transfer (30) or cash "
                        "(10) Mode of Payment instead, or ask to have this one filled "
                        "in."
                    ).format(payment_code)
                )

            entries.append(entry)

        if not entries:
            entries = [{"payment_means_code": MARMIN_DEFAULT_PAYMENT_MEANS_CODE}]

        return entries

    def _build_accounting_supplier_party(self, doc, as_customer=False):
        """Seller party block, built from the Company doctype """
        from frappe.contacts.doctype.address.address import get_default_address

        company_doc = frappe.get_doc("Company", doc.company)

        endpoint_id = self.settings.participant_id
        if not endpoint_id:
            frappe.throw(
                _(
                    "Participant ID (Business Profile ID) is missing on "
                    "E-Invoice Provider Settings - Marmin requires it as "
                    "this invoice's accounting_supplier_party.endpoint_id."
                )
            )

        address_name = get_default_address("Company", company_doc.name)
        if not address_name:
            frappe.throw(
                _(
                    "Company {0} has no Address linked to it - Marmin "
                    "requires a postal_address on accounting_supplier_party. "
                    "Add one under Company > Address and Contacts."
                ).format(company_doc.name)
            )
        address_data = frappe.get_doc("Address", address_name)

        country_dict = country_code_mapping()
        country_code = "AE"
        if address_data.country and address_data.country.lower() in country_dict:
            country_code = country_dict[address_data.country.lower()]

        country_subentity = _marmin_uae_emirate_code(address_data.emirate)
        if country_code == "AE" and not country_subentity:
            frappe.throw(
                _(
                    "Company {0}'s address needs a recognised UAE emirate "
                    "(Abu Dhabi, Dubai, Sharjah, Ajman, Umm Al Quwain, Ras Al "
                    "Khaimah or Fujairah) - Marmin requires this for the "
                    "supplier's postal address."
                ).format(company_doc.name)
            )

      
        if country_code == "AE" and not address_data.phone and not as_customer:
            frappe.throw(
                _(
                    "Company {0}'s address has no Phone. Marmin needs the "
                    "seller's phone number on every e-invoice: add it on the "
                    "Company's address."
                ).format(company_doc.name)
            )

        party = {
            "name": company_doc.company_name,
            "party_name": company_doc.company_name,
            "endpoint_id": endpoint_id,
            "endpoint_scheme_id": MARMIN_ENDPOINT_SCHEME_ID_UAE,
            "email": address_data.email_id,
            "postal_address": {
                "street_name": address_data.address_line1,
                "additional_street_name": address_data.address_line2,
                "city_name": address_data.city,
                "postal_zone": address_data.pincode,
                "country_subentity": country_subentity,
                "country": address_data.country or "United Arab Emirates",
                "country_code": country_code,
            },
        }

        if not as_customer:
            party["telephone"] = address_data.phone

        # Our own Marmin Business Profile ID - on the supplier block for Sales
        # Invoices and on the customer block for Purchase Invoices.
        party["profile_id"] = self.settings.participant_id

        
        if company_doc.tax_id:
            party["party_tax_scheme"] = {
                "company_id": company_doc.tax_id,
                "tax_scheme": "VAT",
            }

        return party

    def _build_accounting_customer_party(self, doc):
        """Buyer party block, built from the same Customer + Address fields
        Flick's own PEPPOL builder already reads (build_uae_invoice_json in
        json_einvoice.py) """
        customer_doc = frappe.get_doc("Customer", doc.customer)

        address_data = None
        if doc.customer_address:
            address_data = frappe.get_doc("Address", doc.customer_address)
        elif customer_doc.customer_primary_address:
            address_data = frappe.get_doc("Address", customer_doc.customer_primary_address)
        if not address_data:
            frappe.throw(_("Customer address not found for {0}").format(doc.customer))

        country_dict = country_code_mapping()
        country_code = "AE"
        if address_data.country and address_data.country.lower() in country_dict:
            country_code = country_dict[address_data.country.lower()]

        if country_code == "AE":
            country_subentity = _marmin_uae_emirate_code(address_data.emirate)
        else:
            # Outside the UAE the region is the address's State/Province
            # (Governorate for Oman); Marmin requires one for every buyer.
            country_subentity = (
                (address_data.get("state") or address_data.get("custom_governorate") or "").strip() or None
            )
            if not country_subentity:
                frappe.throw(
                    _(
                        "Customer {0}'s address {1} needs State/Province/Area - Marmin "
                        "requires the region for a buyer outside the UAE."
                    ).format(doc.customer, address_data.name)
                )
        if country_code == "AE" and not country_subentity:
            frappe.throw(
                _(
                    "Customer {0}'s address needs a recognised UAE emirate (Abu Dhabi, "
                    "Dubai, Sharjah, Ajman, Umm Al Quwain, Ras Al Khaimah or Fujairah) - "
                    "Marmin requires this for the buyer's postal address."
                ).format(doc.customer)
            )

        from einvoice_erpgulf.countries.ae.transaction_types import EXPORT_ENDPOINT_ID, is_export

        # An export (Transaction Type "Exports") goes to Marmin's fixed export
        # endpoint 0235:9900000099; the customer's own Peppol ID is not used.
        endpoint_id = EXPORT_ENDPOINT_ID if is_export(doc) else customer_doc.custom_peppol_id
        if not endpoint_id:
            frappe.throw(
                _(
                    "Customer {0} has no PEPPOL ID (Participant ID) set - Marmin "
                    "requires one on accounting_customer_party.endpoint_id for every "
                    "invoice. Set it on the Customer the same way it's already set "
                    "for Flick."
                ).format(doc.customer)
            )

        party = {
            "name": customer_doc.customer_name,
            "party_name": customer_doc.customer_name,
            "endpoint_id": endpoint_id,
            "endpoint_scheme_id": MARMIN_ENDPOINT_SCHEME_ID_UAE,
            "email": (address_data.email_id or "").strip() or None,  # optional; empty is sent as null
            "postal_address": {
                "street_name": address_data.address_line1,
                "additional_street_name": address_data.address_line2,
                "city_name": address_data.city,
                "postal_zone": address_data.pincode,
                "country_subentity": country_subentity,
                "country": address_data.country or "United Arab Emirates",
                "country_code": country_code,
            },
        }

       
        # party_tax_scheme carries a UAE TRN only. A customer registered in
        # another country (e.g. a Bahrain VAT number) has none to send.
        # An export (Transaction Type "Exports") sends no buyer TRN: it is
        # optional there (PINT AE ibr-135-ae), and a foreign tax number would
        # be rejected as a UAE VAT number.
        if customer_doc.tax_id and country_code == "AE" and not is_export(doc):
            party["party_tax_scheme"] = {
                "company_id": customer_doc.tax_id,
                "tax_scheme": "VAT",
            }

        # Buyer identifier (IBT-046) from the Customer's Buyer Identifier.
        # PINT AE ibr-135-ae needs it, or a buyer TRN, on an invoice that is
        # not an export when the Peppol ID is not a TIN (e.g. a buyer abroad
        # billed with 9900000098). Marmin takes it as party_identification_id
        # without a scheme id (sandbox 30 Dec 2026: approved end to end).
        # Buyer Identifier Scheme (an ICD code, e.g. 0235 for a UAE TIN) goes
        # as party_identification_scheme_id and the identifier without the
        # scheme prefix (Marmin, 31 Dec 2026).
        from einvoice_erpgulf.core.validation import split_buyer_identifier

        buyer_identifier, scheme_id, _prefix = split_buyer_identifier(
            customer_doc.get("custom_buyer_identifier"), customer_doc.get("custom_buyer_identifier_scheme")
        )
        if buyer_identifier:
            party["party_identification_id"] = buyer_identifier
            if scheme_id:
                party["party_identification_scheme_id"] = scheme_id

        # Buyer TIN (Marmin accounting_customer_party.tin) from the Customer's
        # TIN field, for a buyer in the UAE.
        tin = (customer_doc.get("custom_tin") or "").strip()
        if tin and country_code == "AE":
            party["tin"] = tin

        # A Commercial Invoice / Credit Note (480 / 81) to a buyer outside the
        # UAE carries the buyer's home-country commercial registration (CR) as
        # its legal registration: Marmin rejects it otherwise ("Buyer legal
        # registration identifier is mandatory for out of scope invoices",
        # sandbox 22 Dec 2026; Finance chose this route on 23 Dec 2026).
        if country_code != "AE" and _marmin_sales_invoice_type_code(doc) in COMMERCIAL_TYPE_CODES:
            party.update(self._foreign_buyer_legal_registration(doc, customer_doc))

        return party

    def _foreign_buyer_legal_registration(self, doc, customer_doc):
        """scheme_agency_id / company_id / authority_name for a buyer abroad on
        a Commercial Invoice, from the Customer's Trade License fields."""
        from einvoice_erpgulf.core.validation import foreign_commercial_missing

        missing = foreign_commercial_missing(customer_doc)
        if missing:
            frappe.throw(
                _(
                    "Customer {0} is outside the UAE and this is a Commercial Invoice, so Marmin "
                    "needs the customer's commercial registration. Fill in on the Customer: {1}"
                ).format(doc.customer, "; ".join(missing))
            )
        number = customer_doc.get("custom_trade_license_number") or customer_doc.get("trade_licence_no")
        company_id = marmin_registration_id(number)
        if not company_id:
            frappe.throw(
                _(
                    "Customer {0}'s Trade License Number {1} has no letters or numbers. "
                    "Enter the customer's commercial registration (CR) number."
                ).format(doc.customer, frappe.bold(number))
            )
        return {
            "scheme_agency_id": "TL",
            "company_id": company_id,
            "authority_name": customer_doc.custom_legal_registration_authority.strip(),
        }

    def _build_invoice_line(
        self, item, default_vat_category, default_vat_rate, default_exemption_label
    ):
        """One document_lines entry. classified_tax_category reuses the same
        custom_vat_category labels (and per-item Item Tax Template override)
        that the Flick/PEPPOL builder in json_einvoice.py already uses via
        _marmin_vat_category_code() """
        vat_category = default_vat_category
        tax_rate = default_vat_rate
        exemption_label = default_exemption_label

        if item.item_tax_template:
            item_tax_template = frappe.get_doc("Item Tax Template", item.item_tax_template)
            vat_category = item_tax_template.custom_vat_category or default_vat_category
            exemption_label = (
                item_tax_template.custom_vat_exemption_reason_code or default_exemption_label
            )
            if item_tax_template.taxes:
                tax_rate = item_tax_template.taxes[0].tax_rate

        vat_code = _marmin_vat_category_code(vat_category) if vat_category else "S"

        classified_tax_category = {
            "id": vat_code,
            "percent": float(tax_rate or 0),
            "tax_scheme": "VAT",
        }

        if vat_code == "E":
            
            if not exemption_label:
                frappe.throw(
                    _(
                        "Item {0} is VAT-exempt but has no VAT Exemption Reason Code set "
                        "(on its Item Tax Template or on this Sales Invoice) - Marmin "
                        "requires one for exempt lines."
                    ).format(item.item_code)
                )
            code, _sep, description = exemption_label.partition(" - ")
            classified_tax_category["tax_exemption_reason_code"] = code.strip()
            classified_tax_category["tax_exemption_reason"] = (description or exemption_label).strip()

        return {
            "name": item.item_name,
            "description": item.description or item.item_name,
            "quantity": item.qty,
            "unit_code": self._unit_code(item.uom),
            "price": {
                "base_amount": item.net_rate,
                "base_quantity": 1,
            },
            "classified_tax_category": classified_tax_category,
        }

    # ---- incoming invoice import ----
    def parse_incoming_invoice(self, invoice_json):
        """Marmin's JSON: seller in accounting_supplier_party, lines in
        document_lines (price.base_amount, classified_tax_category.percent)."""
        party = invoice_json.get("accounting_supplier_party") or {}
        tax_scheme = party.get("party_tax_scheme") or {}
        seller = invoice_json.get("seller_supplier_party") or {}

        unece_to_uom = {"EA": "Nos"}
        for uom, code in MARMIN_UOM_TO_UNECE_CODE.items():
            unece_to_uom.setdefault(code, uom.title())

        lines = []
        for line in invoice_json.get("document_lines") or []:
            price = line.get("price") or {}
            tax = line.get("classified_tax_category") or {}
            qty = float(line.get("quantity") or 1)
            base_quantity = float(price.get("base_quantity") or 1)
            rate = float(price.get("base_amount") or 0) / base_quantity
            lines.append({
                "name": line.get("name"),
                "description": line.get("description"),
                "qty": qty,
                "uom": unece_to_uom.get(line.get("unit_code") or "EA", "Nos"),
                "rate": rate,
                "amount": float(line.get("line_extension_amount") or qty * rate),
                "vat_rate": float(tax.get("percent") if tax.get("percent") is not None else 5),
            })

        payment_means = invoice_json.get("payment_means") or []
        payment_means_code = None
        if payment_means and isinstance(payment_means[0], dict):
            payment_means_code = payment_means[0].get("payment_means_code")

        return {
            "supplier_name": party.get("party_name") or party.get("name"),
            "vat_number": tax_scheme.get("company_id") or seller.get("id"),
            "posting_date": invoice_json.get("issue_date"),
            "due_date": invoice_json.get("due_date"),
            "currency": invoice_json.get("document_currency_code") or "AED",
            "document_id": invoice_json.get("id") or invoice_json.get("document_number"),
            "conversion_rate": None,
            "payment_means_code": payment_means_code,
            "lines": lines,
        }

    def _unit_code(self, uom):
        """The UOM's E-Invoice Unit Code (UOM master) if set, else Marmin's
        table, else EA."""
        if not uom:
            return "EA"
        from einvoice_erpgulf.core.codes import uom_unit_code_override

        return uom_unit_code_override(uom) or MARMIN_UOM_TO_UNECE_CODE.get(uom.strip().lower(), "EA")


MARMIN_PROVIDER_NAME = "Marmin AI Software Design LLC"


@frappe.whitelist()
def is_marmin_active():
    """True if any Company uses Marmin as its Accredited Service Provider.
    Used by public/js/marmin_party.js to show the Marmin Profile ID field
    on Supplier only when Marmin is actually in use."""
    return bool(
        frappe.db.exists(
            "Company", {"custom_einvoice_provider": MARMIN_PROVIDER_NAME}
        )
    )


MARMIN_WEBHOOK_SIGNATURE_HEADER = MARMIN_SIGNATURE_HEADER
# Marmin sends both signature headers on webhooks until 31 Dec 2026; the old
# one is read only when the new one is missing.
MARMIN_WEBHOOK_SIGNATURE_HEADER_OLD = "x-marmin-signature"


def _marmin_received_webhook_signature():
    headers = frappe.request.headers
    return headers.get(MARMIN_WEBHOOK_SIGNATURE_HEADER) or headers.get(
        MARMIN_WEBHOOK_SIGNATURE_HEADER_OLD
    )


def _verify_marmin_webhook_signature(raw_body, received_signature, webhook_secret):
    """HMAC-SHA256(key=webhook_secret, message=raw_body), base64-encoded -
    this is exactly Marmin's own verifyWebhookSignature function from
    their Webhook Signature Verification docs page, translated from the
    JS sample given there."""
    if not received_signature or not webhook_secret:
        return False

    body_bytes = raw_body if isinstance(raw_body, bytes) else raw_body.encode("utf-8")
    expected_signature = base64.b64encode(
        hmac.new(webhook_secret.encode("utf-8"), body_bytes, hashlib.sha256).digest()
    ).decode("utf-8")

    return hmac.compare_digest(expected_signature, received_signature)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
def marmin_webhook_listener():
    """Listener for Marmin's webhook events - the URL
    get_webhook_listener_url() above hands you to paste into the Marmin
    Web Application's Developer Dashboard > Webhooks config screen."""
    raw_body = frappe.request.get_data()  # raw bytes - see the signature note above

    try:
        payload = json.loads(raw_body)
    except Exception:
        frappe.log_error(title="Marmin Webhook Invalid JSON", message=frappe.get_traceback())
        frappe.local.response["http_status_code"] = 400
        return {"received": False, "error": "invalid JSON"}

    # Any other failure: a short answer and an Error Log, never Frappe's
    # default 417 with the traceback in the body (seen on UAT, 21 Dec 2026).
    # 500 tells Marmin to retry, so the event arrives once the cause is fixed.
    try:
        return _receive_marmin_webhook(raw_body, payload)
    except Exception:
        frappe.db.rollback()
        frappe.log_error(
            title="Marmin Webhook Error",
            message=f"webhook_event_id {payload.get('webhook_event_id')}\n\n{frappe.get_traceback()}",
        )
        frappe.db.commit()  # nosemgrep: frappe-manual-commit
        frappe.local.response["http_status_code"] = 500
        return {"received": False, "error": "internal error, logged"}


def _receive_marmin_webhook(raw_body, payload):
    profile_id = payload.get("profile_id")
    resource_id = payload.get("resource_id")
    event_type = payload.get("event_type")
    webhook_event_id = payload.get("webhook_event_id")

    settings_name = frappe.db.get_value(
        "E-Invoice Provider Settings",
        {"provider": "Marmin AI Software Design LLC", "participant_id": profile_id},
        "name",
    )
    if not settings_name:
        frappe.log_error(
            title="Marmin Webhook Unknown Profile",
            message=f"No E-Invoice Provider Settings row found for Marmin profile_id "
            f"{profile_id} (webhook_event_id {webhook_event_id})",
        )
        frappe.local.response["http_status_code"] = 404
        return {"received": False, "error": "unknown profile_id"}

    settings = frappe.get_doc("E-Invoice Provider Settings", settings_name)
    webhook_secret = settings.get_password("webhook_secret", raise_exception=False)
    if not webhook_secret:
        frappe.log_error(
            title="Marmin Webhook Secret Missing",
            message=f"Webhook Secret is empty in E-Invoice Provider Settings {settings_name}, so Marmin "
            f"webhook_event_id {webhook_event_id} (profile_id {profile_id}) cannot be verified. "
            "Copy the Signing Secret from the Marmin Developer Dashboard > Webhooks > Manage "
            "Signing Secret into it. Marmin retries the event.",
        )
        frappe.db.commit()  # nosemgrep: frappe-manual-commit
        frappe.local.response["http_status_code"] = 500
        return {"received": False, "error": "webhook secret not set"}
    received_signature = _marmin_received_webhook_signature()

    if not _verify_marmin_webhook_signature(raw_body, received_signature, webhook_secret):
        
        frappe.log_error(
            title="Marmin Webhook Signature Mismatch",
            message=f"Signature check failed for Marmin webhook_event_id "
            f"{webhook_event_id} (profile_id {profile_id}) - header "
            f"checked: {MARMIN_WEBHOOK_SIGNATURE_HEADER} (or {MARMIN_WEBHOOK_SIGNATURE_HEADER_OLD})",
        )
        frappe.local.response["http_status_code"] = 401
        return {"received": False, "error": "signature verification failed"}

    
    # Acknowledge at once (Marmin: answer within seconds, heavy work async,
    # 03 Dec 2026): keep the event, then refresh the status in the background.
    log = frappe.get_doc(
        {
            "doctype": "E-Invoice Webhook Log",
            "webhook_response": raw_body.decode("utf-8", errors="replace"),
            "document_id": resource_id,
            "participant_id": profile_id,
            "event_type": event_type,
        }
    ).insert(ignore_permissions=True)
    # The event is kept, but nothing runs for a company with e-invoicing off.
    if resource_id and _company_einvoice_enabled(settings.company):
        frappe.enqueue(
            "einvoice_erpgulf.countries.ae.providers.marmin.adapter.process_marmin_webhook_event",
            queue="short",
            enqueue_after_commit=True,
            log_name=log.name,
            settings_name=settings_name,
        )
    frappe.db.commit()  # nosemgrep: frappe-manual-commit

    return {"received": True, "queued": bool(resource_id)}


def _company_einvoice_enabled(company):
    return bool(company) and bool(frappe.db.get_value("Company", company, "custom_einvoice_enabled"))


def process_marmin_webhook_event(log_name, settings_name):
    """Background job for one Marmin webhook event: find the document by its
    Marmin document ID, fetch its Peppol status logs and store the reporting
    status on the log row and the document."""
    log = frappe.get_doc("E-Invoice Webhook Log", log_name)
    resource_id = log.document_id
    if not resource_id:
        return
    # Queued while e-invoicing was on, run after it was switched off: skip.
    company = frappe.db.get_value("E-Invoice Provider Settings", settings_name, "company")
    if not _company_einvoice_enabled(company):
        return

    sales_invoice_row = frappe.db.get_value(
        "Sales Invoice", {"custom_document_id": resource_id}, ["name", "is_return"], as_dict=True
    )
    purchase_invoice_row = None if sales_invoice_row else frappe.db.get_value(
        "Purchase Invoice", {"custom_document_id": resource_id}, ["name", "is_return"], as_dict=True
    )
    purchase_invoice_name = purchase_invoice_row.name if purchase_invoice_row else None
    journal_entry_name = None
    if not sales_invoice_row and not purchase_invoice_row and frappe.db.has_column(
        "Journal Entry", "custom_document_id"
    ):
        journal_entry_name = frappe.db.get_value("Journal Entry", {"custom_document_id": resource_id}, "name")

    if journal_entry_name:
        resource_path = "sales-credit-notes"
    elif purchase_invoice_row and purchase_invoice_row.is_return:
        resource_path = MARMIN_PURCHASE_CREDIT_NOTE_PATH
    elif purchase_invoice_name:
        resource_path = "purchase-invoices"
    elif sales_invoice_row and sales_invoice_row.is_return:
        resource_path = "sales-credit-notes"
    else:
        resource_path = "sales-invoices"

    adapter = MarminAdapter(frappe.get_doc("E-Invoice Provider Settings", settings_name))
    reporting_status = None
    try:
        base_url = adapter.get_base_url()
        url = f"{base_url}/api/{resource_path}/{resource_id}/peppol-status-logs"
        response = requests.get(url, headers=adapter.get_auth_headers(), timeout=MARMIN_HTTP_TIMEOUT)
        try:
            status_log_body = response.json()
        except Exception:
            status_log_body = response.text
        reporting_status = adapter.resolve_reporting_status(resource_path, resource_id, status_log_body)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Marmin Webhook Status Refetch Error")

    if not reporting_status:
        return
    from einvoice_erpgulf.core.status_sync import set_reporting_status

    frappe.db.set_value("E-Invoice Webhook Log", log_name, "reporting_status", reporting_status)
    status_logs = status_log_body if isinstance(status_log_body, list) else None
    if sales_invoice_row:
        set_reporting_status("Sales Invoice", sales_invoice_row.name, reporting_status, status_logs)
    if purchase_invoice_name:
        frappe.db.set_value("Purchase Invoice", purchase_invoice_name, "custom_reporting_status", reporting_status)
    if journal_entry_name:
        set_reporting_status("Journal Entry", journal_entry_name, reporting_status, status_logs)
    frappe.db.commit()  # nosemgrep: frappe-manual-commit