"""Clear the e-invoice details an amended Sales Invoice / Journal Entry copied
from its cancelled document (see core/amend.py)."""

from einvoice_erpgulf.core.amend import repair_amended_documents


def execute():
	repair_amended_documents()
