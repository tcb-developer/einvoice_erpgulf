import frappe
from frappe import _
from frappe.model.document import Document


class EInvoiceSettings(Document):
	def validate(self):
		seen = set()
		for row in self.failure_email_users:
			if row.user in seen:
				frappe.throw(_("Row {0}: user {1} is listed twice.").format(row.idx, frappe.bold(row.user)))
			seen.add(row.user)
			if row.enabled and not row.email:
				frappe.throw(_("Row {0}: user {1} has no email address.").format(row.idx, frappe.bold(row.user)))
