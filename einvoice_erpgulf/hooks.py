app_name = "einvoice_erpgulf"
app_title = "einvoice_erpgulf"
app_publisher = "ERPGulf.com"
app_description = "E-Invoice app for ERPNext that can be adopted for any country from ERPGulf.com"
app_email = "support@erpgulf.com"
app_license = "mit"
required_apps = ["erpnext"]


app_include_js = [
    "/assets/einvoice_erpgulf/js/erpgulf_credits.js",
    # Force Submit button of the Sales Invoice e-invoice pre-check pop-up.
    "/assets/einvoice_erpgulf/js/einvoice_force_submit.js",
]

# =====================================================================
# COUNTRIES
# =====================================================================
# One entry per country the app supports. The key is the country name
# exactly as it appears on Company > Country. The value is the profile
# class for that country: countries/<cc>/profile.py, which holds the
# national rules (Peppol identifier scheme, tax-ID rule, tax categories,
# region codes, currency decimals, customization IDs, labels for the UI).
#
# When a Company has this country, the app loads this profile and every
# provider adapter for that Company receives it as self.profile.
#
# To add a country:
#   1. write countries/<cc>/profile.py (subclass PintProfile or EN16931Profile)
#   2. add countries/<cc>/fixtures/custom_field.json for its own fields
#   3. add one line here
#   4. add an empty "<CC>": {} block under einvoice_providers below
#   5. bench --site <site> migrate   (installs the country fields for
#      every country that has a Company, and refreshes the dropdowns)
einvoice_countries = {
    "United Arab Emirates": "einvoice_erpgulf.countries.ae.profile.AeProfile",
    "Oman": "einvoice_erpgulf.countries.om.profile.OmProfile",
    "Belgium": "einvoice_erpgulf.countries.be.profile.BeProfile",
}


# =====================================================================
# PROVIDERS  (ASPs / Peppol access points / accredited platforms)
# =====================================================================
# Grouped by ISO country code. Inside each country: the provider name
# exactly as it must appear in the dropdowns (Company > E-Invoice
# Provider and E-Invoice Provider Settings > Provider) -> the adapter
# class that talks to that provider's API.
#
# A provider is selectable only if it is listed here; Company and
# Provider Settings refuse any other name. The dropdowns are extended
# automatically with every name below on bench migrate; nothing has to
# be edited in the DocType or the Custom Field.
#
# A provider accredited in more than one country gets its own folder in
# each (countries/ae/providers/flick/, countries/om/providers/flick/).
# A country folder never imports from another country.
#
# To add a provider:
#   1. write countries/<cc>/providers/<name>/adapter.py
#      (class subclassing einvoice_erpgulf.core.base.BaseAdapter)
#   2. add one line under its country here
#   3. bench --site <site> clear-cache && bench --site <site> migrate,
#      then restart the workers (hooks are cached in Redis)
einvoice_providers = {
    "AE": {
        "Flick Network L.L.C": "einvoice_erpgulf.countries.ae.providers.flick.adapter.FlickAdapter",
        "Marmin AI Software Design LLC": "einvoice_erpgulf.countries.ae.providers.marmin.adapter.MarminAdapter",
        "Suntech Business Solutions DMCC": "einvoice_erpgulf.countries.ae.providers.suntech.adapter.SuntechAdapter",
        # "Fynamics Techno Solutions FZCO": "einvoice_erpgulf.countries.ae.providers.fynamics.adapter.FynamicsAdapter",
        "A-Cube": "einvoice_erpgulf.countries.ae.providers.acube.adapter.ACubeAdapter",
    },
    "OM": {
        # Oman-accredited providers, each in its own Oman folder:
        "Flick Network L.L.C": "einvoice_erpgulf.countries.om.providers.flick.adapter.FlickAdapter",
    },
    "BE": {
        # Peppol access points for Belgium:
        # "Access Point Name": "einvoice_erpgulf.countries.be.providers.<name>.adapter.<Name>Adapter",
        "A-Cube": "einvoice_erpgulf.countries.be.providers.acube.adapter.ACubeAdapter",
    
    },
}


# =====================================================================
# Install / migrate
# =====================================================================
# core/setup.py installs the country fields for every country that has a
# Company and appends every registered provider name to the dropdowns.
after_install = "einvoice_erpgulf.core.setup.after_install"
after_migrate = "einvoice_erpgulf.core.setup.after_migrate"


# =====================================================================
# Print formats
# =====================================================================
# Used by the Sales Invoice / Journal Entry print formats (see
# countries/ae/print_details.py): e-invoice lines (only once the e-invoice
# exists), the Tax / Commercial title, the Credit Note Journal Entry line, the
# BILL FROM / BILL TO registration lines, each line's Tax Category and the VAT
# breakdown with the e-invoice totals.
jinja = {
    "methods": [
        "einvoice_erpgulf.countries.ae.print_details.einvoice_details_html",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_details_rows",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_credit_note_line",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_document_title",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_party_lines",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_line_vat",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_line_tax_type",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_line_tax_rate",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_line_vat_amount",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_vat_summary_html",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_vat_summary_rows",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_totals",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_vat_breakdown_rows",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_bank_details_html",
        "einvoice_erpgulf.countries.ae.print_details.einvoice_summary_block",
    ],
}


# =====================================================================
# Client scripts
# =====================================================================
doctype_js = {
    "Sales Invoice": [
        "public/js/einvoice_common.js",
        "public/js/einvoice_resubmit.js",
        "public/js/sales_invoice.js",
        "public/js/transaction_type_code.js",
        "public/js/payment_means.js",
        "public/js/tooltip.js",
        "public/js/badge_sales.js",
        
    ],
    "Purchase Invoice": [
        "public/js/einvoice_common.js",
        "public/js/purchase.js",
        "public/js/tooltip_pos.js",
        "public/js/badges_purchase.js",
    ],
    "E-Invoice Provider Settings": "public/js/e_invoice_provider_settings.js",
    "Supplier": "public/js/marmin_party.js",
    "Address": "public/js/oman_fields.js",
    "Journal Entry": [
        "public/js/einvoice_common.js",
        "public/js/einvoice_resubmit.js",
        "public/js/journal_entry_einvoice.js",
    ],
    "Item Tax Template": "public/js/oman_fields.js",
}
doctype_list_js = {
    "Sales Invoice": "public/js/bulk_submit.js",
    "Purchase Invoice": "public/js/bulk_submit_pur.js",
}


# =====================================================================
# Document events
# =====================================================================
# "Cancel All" on a document with submitted linked documents cancels those
# first; the e-invoice cancel checks run before that (core/cancel_guard.py).
override_whitelisted_methods = {
    "frappe.desk.form.linked_with.get_submitted_linked_docs": "einvoice_erpgulf.core.cancel_guard.get_submitted_linked_docs",
}

# Link search on E-Invoice UOM: exact code or unit name first.
standard_queries = {
    "E-Invoice UOM": "einvoice_erpgulf.e_invoice.doctype.e_invoice_uom.e_invoice_uom.search_einvoice_uom",
}

doc_events = {
    # TIN on Customer: 10 digits starting with 1, same as its TRN / Peppol ID.
    # Buyer Identifier: scheme prefix split off into Buyer Identifier Scheme.
    "Customer": {
        "validate": [
            "einvoice_erpgulf.core.validation.validate_customer_tin",
            "einvoice_erpgulf.core.validation.validate_customer_buyer_identifier",
        ],
    },
    "Company": {
        "validate": [
            "einvoice_erpgulf.core.validation.validate_company_provider",
        ],
    },
    "Sales Invoice": {
        # An amendment is a new e-invoice: no copied Document ID / statuses.
        "before_insert": "einvoice_erpgulf.core.amend.clear_einvoice_result_on_amend",
        # A new invoice without Transaction Types takes the customer's.
        "before_validate": [
            "einvoice_erpgulf.countries.ae.transaction_types.apply_customer_transaction_types",
            # SRR 2023 credit notes carry the SRR's Invoice No.
            "einvoice_erpgulf.countries.ae.providers.marmin.credit_note_reference.fill_srr_invoice_no",
        ],
        "validate": [
            # Free Trade Zone and Exports are set by the system, then the code is stored.
            "einvoice_erpgulf.countries.ae.transaction_types.set_auto_transaction_types",
            "einvoice_erpgulf.countries.ae.transaction_types.set_transaction_type_code",
            # VAT Category = the lines' category, or "Mixed" (read-only summary).
            "einvoice_erpgulf.countries.ae.vat_category.set_invoice_vat_category",
        ],
        "on_submit": "einvoice_erpgulf.core.submit_sales.generate_and_send_einvoice",
        "before_submit": [
            # Every e-invoice check at once, in one pop-up with Force Submit
            # (replaces validate_accredited_service_provider and
            # validate_transaction_type_details for Sales Invoice).
            "einvoice_erpgulf.core.precheck.validate_sales_invoice_einvoice",
            "einvoice_erpgulf.core.credit_note_rate.warn_lower_credit_note_rates",
        ],
        "before_cancel": "einvoice_erpgulf.core.validation.block_cancel_if_reported",
        # UAE credit note prints without minus signs (FTA).
        "before_print": [
            "einvoice_erpgulf.countries.ae.print_details.credit_note_print_without_minus",
            # No e-invoice fields on prints of a company with e-invoicing off.
            "einvoice_erpgulf.core.print_hide.hide_einvoice_fields_when_off",
        ],
    },
    # The customer's e-invoice details are checked before the order stage too.
    "Quotation": {
        "before_submit": "einvoice_erpgulf.core.validation.validate_customer_einvoice_details",
    },
    "Sales Order": {
        "before_submit": "einvoice_erpgulf.core.validation.validate_customer_einvoice_details",
    },
    # Credit Note Journal Entry -> stand-alone credit note e-invoice (UAE, Marmin)
    "Journal Entry": {
        "before_insert": "einvoice_erpgulf.core.amend.clear_einvoice_result_on_amend",
        "validate": "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.validate",
        "before_submit": [
            # VAT Category must agree with the VAT line (S <-> a VAT line).
            "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.validate_vat_category",
            "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.validate_vat_amount",
            # Select Item and its mapped ledger must agree (Finance point 6).
            "einvoice_erpgulf.countries.ae.providers.marmin.credit_note_items.validate_item_ledger",
        ],
        "on_submit": "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.on_submit",
        "before_cancel": "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry.before_cancel",
        "before_print": "einvoice_erpgulf.core.print_hide.hide_einvoice_fields_when_off",
    },
    # Credit Note Ledger of a Credit Note Services item: one-to-one with the item.
    "Item": {
        "validate": "einvoice_erpgulf.countries.ae.providers.marmin.credit_note_items.validate_item",
    },
    "Purchase Invoice": {
        "on_submit": "einvoice_erpgulf.core.send_purchase.generate_and_send_einvoice",
        "before_submit": "einvoice_erpgulf.core.validation.validate_accredited_service_provider",
        "before_cancel": "einvoice_erpgulf.core.validation.block_cancel_if_reported",
        # No e-invoice fields on prints while Purchase Invoice e-invoicing is off.
        "before_print": "einvoice_erpgulf.core.print_hide.hide_purchase_einvoice_fields_when_off",
    },
}


# =====================================================================
# Fixtures: the shared (country-neutral) custom fields.
# Country-specific fields live in countries/<cc>/fixtures and are
# installed by core/setup.py, not by this list.
# =====================================================================
fixtures = [
    {"dt": "Custom Field", "filters": [["module", "=", "E-Invoice"]]},
]


# =====================================================================
# Scheduler
# =====================================================================
scheduler_events = {
    # Long queue on purpose: the e-invoice sends run on the default queue,
    # and this email must still go out when that queue is stuck.
    "hourly_long": [
        "einvoice_erpgulf.core.failure_notification.send_failed_einvoice_email",
    ],
    "cron": {
        "* * * * *": [
            "einvoice_erpgulf.core.webhook.update_webhook_logs",
        ],
        "*/5 * * * *": [
            "einvoice_erpgulf.core.status_sync.sync_pending_invoices",
            "einvoice_erpgulf.core.submit_sales.retry_unsent_einvoices",
        ],
    }
}

import einvoice_erpgulf.core.return_validation  # noqa: E402,F401