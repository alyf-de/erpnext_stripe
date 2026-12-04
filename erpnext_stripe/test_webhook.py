import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe

from erpnext_stripe import webhook
from erpnext_stripe.handlers import invoice_finalized


class TestWebhook(unittest.TestCase):
	def dispatch(self, callback, secret="configured", payload=None):
		event = {"type": "customer.created"}
		settings = Mock()
		settings.get_password.side_effect = lambda field, **kwargs: secret
		response = {}
		with (
			patch.object(
				webhook.frappe, "request", SimpleNamespace(data=payload or json.dumps(event), headers={})
			),
			patch.object(webhook.frappe, "get_single", return_value=settings),
			patch.object(webhook.frappe, "set_user"),
			patch.object(webhook.frappe, "get_attr", return_value=callback),
			patch.object(webhook.frappe, "log_error"),
			patch.object(webhook.frappe, "db") as db,
			patch.object(webhook.frappe.local, "response", response),
			patch.object(webhook, "configure_stripe"),
			patch.object(webhook.stripe.Webhook, "construct_event", return_value=event),
		):
			result = webhook.handler()
			return result, response, db

	def test_dispatch_failure_rolls_back_and_returns_retryable_status(self):
		callback = Mock(side_effect=RuntimeError("failure after write"))
		result, response, db = self.dispatch(callback)
		self.assertFalse(result["success"])
		self.assertEqual(response["http_status_code"], 500)
		db.savepoint.assert_called_once_with("stripe_webhook")
		db.rollback.assert_called_once_with(save_point="stripe_webhook")

	def test_success_does_not_roll_back(self):
		result, response, db = self.dispatch(Mock())
		self.assertTrue(result["success"])
		self.assertNotIn("http_status_code", response)
		db.rollback.assert_not_called()

	def test_missing_configuration_never_dispatches_unsigned_event(self):
		callback = Mock()
		result, response, _db = self.dispatch(callback, secret=None)
		self.assertFalse(result["success"])
		self.assertEqual(response["http_status_code"], 503)
		callback.assert_not_called()

	def test_invalid_json_returns_client_error(self):
		result, response, _db = self.dispatch(Mock(), payload="{")
		self.assertFalse(result["success"])
		self.assertEqual(response["http_status_code"], 400)

	def test_saved_draft_or_skipped_nonzero_invoice_is_not_acknowledged(self):
		event = SimpleNamespace(data=SimpleNamespace(object=SimpleNamespace(id="in_test", total=1000)))
		with (
			patch.object(invoice_finalized, "create_invoice"),
			patch.object(frappe.db, "exists", return_value=False),
		):
			with self.assertRaises(frappe.ValidationError):
				invoice_finalized.handle(event)

	def test_submitted_duplicate_and_zero_invoice_are_acknowledged(self):
		for total, exists in ((1000, True), (0, False)):
			with (
				self.subTest(total=total),
				patch.object(invoice_finalized, "create_invoice"),
				patch.object(frappe.db, "exists", return_value=exists),
			):
				event = SimpleNamespace(
					data=SimpleNamespace(object=SimpleNamespace(id="in_test", total=total))
				)
				invoice_finalized.handle(event)
