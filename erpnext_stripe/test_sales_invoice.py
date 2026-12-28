import frappe
from frappe.tests import IntegrationTestCase


class TestSalesInvoice(IntegrationTestCase):
	def test_stripe_invoice_has_no_einvoice_profile(self):
		self.assertFalse(_get_profile_after_before_validate(stripe_id="in_test"))

	def test_other_invoice_keeps_einvoice_profile(self):
		self.assertEqual(_get_profile_after_before_validate(stripe_id=None), "EXTENDED")


def _get_profile_after_before_validate(stripe_id: str | None) -> str | None:
	invoice = frappe.new_doc("Sales Invoice")
	invoice.stripe_id = stripe_id
	invoice.einvoice_profile = "EXTENDED"
	invoice.run_method("before_validate")
	return invoice.einvoice_profile
