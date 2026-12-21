import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import validate_email_address


class EInvoiceSettings(Document):
	def validate(self):
		# Send To: a row has a User (its email is taken from the user) or only
		# a typed Email. The Email is required either way.
		seen = set()
		for row in self.failure_email_users:
			if row.user:
				email = frappe.db.get_value("User", row.user, "email")
				if not email:
					frappe.throw(
						_("Row {0}: user {1} has no email address. Add it on the user, or remove the user and type the email.").format(
							row.idx, frappe.bold(row.user)
						)
					)
				row.email = email
			row.email = (row.email or "").strip()
			if not row.email:
				frappe.throw(_("Row {0}: select a User or type an Email.").format(row.idx))
			if not validate_email_address(row.email):
				frappe.throw(_("Row {0}: {1} is not a valid email address.").format(row.idx, frappe.bold(row.email)))
			key = row.email.lower()
			if key in seen:
				frappe.throw(_("Row {0}: {1} is listed twice.").format(row.idx, frappe.bold(row.email)))
			seen.add(key)
		self.failure_email_sender_name = " ".join((self.failure_email_sender_name or "").split())
		if re.search(r"[^A-Za-z0-9\u00C0-\u024F/_' ]", self.failure_email_sender_name):
			frappe.throw(
				_("Sender Name can have only letters, numbers and spaces (for example Newcom E Invoicing): the mail system removes a hyphen and most other symbols.")
			)
		roles = set()
		for row in self.get("force_submit_roles") or []:
			if row.role in roles:
				frappe.throw(_("Force Submit Roles row {0}: role {1} is listed twice.").format(row.idx, frappe.bold(row.role)))
			roles.add(row.role)
