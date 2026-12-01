"""Select Item options of a Credit Note Journal Entry and the ledger each one
goes with (Finance, 01 Dec 2026, point 6):

    Price/Promo support provided to Customers  ->  Price Support
    Rebate charged by Customer                 ->  Fixed Rebate
    Customer PLA Rebate                        ->  Pass-through Rebate

The ledger is kept on the service item itself ("Credit Note Ledger", item
group Credit Note Services). The mapping is one-to-one: an item has one
ledger and a ledger belongs to one item. On a Credit Note entry:

* a mapped ledger in the Accounting Entries fills Select Item (on save, and
  at once on the form);
* before submit the combination must be right: no two mapped ledgers of
  different items in one entry, the item that goes with the ledger, and a
  mapped item only together with its own ledger.

Ledgers without an item (Order Processing Fees, MDF and the rest) keep any
Select Item.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_link_to_form

ITEM_GROUP = "Credit Note Services"
LEDGER_FIELD = "custom_credit_note_ledger"

# (item, account name of its ledger, without the company abbreviation)
DEFAULT_ITEMS = (
	("Price Support", "Price/Promo support provided to Customers"),
	("Fixed Rebate", "Rebate charged by Customer"),
	("Pass-through Rebate", "Customer PLA Rebate"),
)

NOT_A_LEDGER_TYPES = {"Receivable", "Payable", "Tax"}


def _has_field():
	return frappe.get_meta("Item").has_field(LEDGER_FIELD)


# ------------------------------------------------------------------ Item
def validate_item(doc, method=None):
	"""Item validate: the Credit Note Ledger must be a usable ledger, only on a
	Credit Note Services item, and not already taken by another item."""
	ledger = doc.get(LEDGER_FIELD)
	if not ledger:
		return
	if doc.get("item_group") != ITEM_GROUP:
		frappe.throw(
			_("Credit Note Ledger can be set only on an item of the item group {0}.").format(frappe.bold(ITEM_GROUP)),
			title=_("Credit Note Ledger"),
		)
	account = frappe.db.get_value(
		"Account", ledger, ["is_group", "disabled", "account_type", "root_type"], as_dict=True
	)
	if not account:
		frappe.throw(_("Account {0} does not exist.").format(frappe.bold(ledger)), title=_("Credit Note Ledger"))
	if cint(account.is_group) or cint(account.disabled):
		frappe.throw(
			_("Credit Note Ledger {0} must be an enabled ledger, not a group account.").format(frappe.bold(ledger)),
			title=_("Credit Note Ledger"),
		)
	if account.account_type in NOT_A_LEDGER_TYPES:
		frappe.throw(
			_("Credit Note Ledger {0} cannot be a {1} account; choose the ledger the credit is posted to.").format(
				frappe.bold(ledger), account.account_type
			),
			title=_("Credit Note Ledger"),
		)
	other = frappe.db.get_value("Item", {LEDGER_FIELD: ledger, "name": ["!=", doc.name]}, "name")
	if other:
		frappe.throw(
			_("Ledger {0} is already the Credit Note Ledger of item {1}. A ledger can belong to one item only.").format(
				frappe.bold(ledger), get_link_to_form("Item", other)
			),
			title=_("Credit Note Ledger"),
		)


# ------------------------------------------------------------ Journal Entry
def ledger_items(company):
	"""{ledger: item} for the company's mapped Credit Note Services items."""
	if not _has_field():
		return {}
	rows = frappe.get_all(
		"Item",
		filters={"item_group": ITEM_GROUP, "disabled": 0, LEDGER_FIELD: ["is", "set"]},
		fields=["name", LEDGER_FIELD],
	)
	company_ledgers = set(
		frappe.get_all(
			"Account", filters={"company": company, "name": ["in", [r[LEDGER_FIELD] for r in rows] or [""]]}, pluck="name"
		)
	)
	return {r[LEDGER_FIELD]: r.name for r in rows if r[LEDGER_FIELD] in company_ledgers}


def _mapped_in_entry(doc):
	"""{item: [ledgers]} for the mapped ledgers in the entry's Accounting Entries."""
	mapping = ledger_items(doc.company)
	found = {}
	for row in doc.get("accounts") or []:
		item = mapping.get(row.get("account"))
		if item and row.account not in found.setdefault(item, []):
			found[item].append(row.account)
	return found


def fill_select_item(doc):
	"""validate: an empty Select Item takes the item of the entry's mapped ledger."""
	if doc.get("custom_einvoice_item"):
		return
	found = _mapped_in_entry(doc)
	if len(found) == 1:
		doc.custom_einvoice_item = next(iter(found))


def validate_item_ledger(doc, method=None):
	"""before_submit: Select Item and the mapped ledgers must agree."""
	from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import applies

	if not applies(doc):
		return
	found = _mapped_in_entry(doc)
	item = doc.get("custom_einvoice_item")

	if len(found) > 1:
		lines = "".join(
			"<li>{0}: {1}</li>".format(frappe.bold(i), ", ".join(found[i])) for i in sorted(found)
		)
		frappe.throw(
			_("This credit note uses ledgers that belong to different Select Item options:")
			+ f"<ul>{lines}</ul>"
			+ _("An e-invoice carries one item, so post each of them as a separate credit note."),
			title=_("Select Item and ledger do not match"),
		)
	if found:
		expected, ledgers = next(iter(found.items()))
		if item != expected:
			frappe.throw(
				_("Ledger {0} goes with Select Item {1}, but {2} is selected. Choose {1} in Select Item.").format(
					frappe.bold(ledgers[0]), frappe.bold(expected), frappe.bold(item or _("nothing"))
				),
				title=_("Select Item and ledger do not match"),
			)
		return
	own_ledger = frappe.db.get_value("Item", item, LEDGER_FIELD) if item and _has_field() else None
	if own_ledger:
		frappe.throw(
			_("Select Item {0} goes with ledger {1}, which is not in the Accounting Entries. Use that ledger, or choose another Select Item.").format(
				frappe.bold(item), frappe.bold(own_ledger)
			),
			title=_("Select Item and ledger do not match"),
		)


@frappe.whitelist()
def get_ledger_items(company):
	"""For the Journal Entry form: {ledger: item} of the company."""
	return ledger_items(company) if company else {}


# ------------------------------------------------------------ after_migrate
def ensure_credit_note_items():
	"""Create Price Support, Fixed Rebate and Pass-through Rebate (Credit Note
	Services) if missing, and give a new or ledger-less one its ledger in each
	e-invoicing company, unless another item already has that ledger."""
	if not _has_field() or not frappe.db.exists("Item Group", ITEM_GROUP):
		return
	companies = frappe.get_all("Company", filters={"custom_einvoice_enabled": 1}, pluck="name") if frappe.get_meta(
		"Company"
	).has_field("custom_einvoice_enabled") else []
	for item_name, account_name in DEFAULT_ITEMS:
		try:
			item = frappe.db.get_value("Item", {"item_name": item_name, "item_group": ITEM_GROUP}, "name")
			if not item:
				doc = frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": item_name,
						"item_name": item_name,
						"description": item_name,
						"item_group": ITEM_GROUP,
						"is_stock_item": 0,
						"include_item_in_manufacturing": 0,
						"stock_uom": "Nos",
					}
				)
				doc.flags.ignore_mandatory = True
				doc.insert(ignore_permissions=True)
				item = doc.name
			if frappe.db.get_value("Item", item, LEDGER_FIELD):
				continue
			for company in companies:
				ledger = frappe.db.get_value(
					"Account", {"company": company, "account_name": account_name, "is_group": 0}, "name"
				)
				if ledger and not frappe.db.exists("Item", {LEDGER_FIELD: ledger}):
					frappe.db.set_value("Item", item, LEDGER_FIELD, ledger, update_modified=False)
					break
		except Exception:
			frappe.log_error(title=f"E-invoice: credit note item {item_name}")
