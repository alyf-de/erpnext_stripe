from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from stripe import Event


import frappe

from erpnext_stripe.operations.create_invoice import run as create_invoice


def handle(event: Event):
	"""
	Creates a Sales Invoice from a Stripe Invoice. Submit. Attach PDF.
	"""
	create_invoice(event.data.object)
	invoice = event.data.object
	if invoice.total and not frappe.db.exists("Sales Invoice", {"stripe_id": invoice.id, "docstatus": 1}):
		frappe.throw("Stripe invoice was not submitted. Correct the import error and retry the event.")
