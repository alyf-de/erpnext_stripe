import hashlib
import hmac
import json
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import frappe
import frappe.app
from werkzeug.test import Client

from erpnext_stripe.handlers import customer_created


class TestWebhookRequest(unittest.TestCase):
	def test_failed_request_rolls_back_real_writes_and_returns_500(self):
		# A WSGI request destroys its Frappe context. Keep it separate from the test runner's connection.
		site = frappe.local.site
		sites_path = str(Path(frappe.local.sites_path).resolve())
		created_names = []
		signing_secret = "local-request-test-secret"
		settings = Mock()
		credentials = {"api_key": "local-request-test-key", "webhook_secret": signing_secret}
		settings.get_password.side_effect = lambda field, **kwargs: credentials[field]
		get_single = frappe.get_single

		def test_settings(doctype, *args, **kwargs):
			return settings if doctype == "ERPNext Stripe Settings" else get_single(doctype, *args, **kwargs)

		def write_record(event, *, fail):
			doc = frappe.get_doc(
				{"doctype": "ToDo", "description": "Stripe request rollback regression"}
			).insert()
			created_names.append(doc.name)
			if fail:
				raise RuntimeError("deliberate failure after a real write")

		def request():
			body = json.dumps(
				{
					"id": "evt_local_request",
					"object": "event",
					"type": "customer.created",
					"data": {"object": {"id": "cus_local_request", "object": "customer"}},
				}
			).encode()
			timestamp = int(time.time())
			digest = hmac.new(
				signing_secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256
			).hexdigest()
			response = Client(frappe.app.application).post(
				"/api/method/erpnext_stripe.webhook.handler",
				data=body,
				headers={"X-Frappe-Site-Name": site, "Stripe-Signature": f"t={timestamp},v1={digest}"},
				content_type="application/json",
				buffered=True,
			)
			try:
				return response.status_code, response.json["message"]
			finally:
				response.close()

		def inspect_records(*, cleanup=False):
			frappe.init(site, sites_path=sites_path)
			frappe.connect()
			try:
				if cleanup:
					frappe.db.delete("ToDo", {"name": ["in", created_names]})
					frappe.db.commit()
				else:
					return [bool(frappe.db.exists("ToDo", name)) for name in created_names]
			finally:
				frappe.destroy()

		with (
			ThreadPoolExecutor(max_workers=1) as executor,
			patch.object(frappe.app, "_sites_path", sites_path),
			patch.object(frappe, "get_single", side_effect=test_settings),
			patch.object(frappe, "log_error"),
			patch.object(frappe.app.frappe, "_dev_server", False),
			patch("stripe.api_key"),
			patch("stripe.api_version"),
		):
			try:
				# Positive control: the same request path must commit a successful handler's write.
				with patch.object(
					customer_created, "handle", side_effect=lambda event: write_record(event, fail=False)
				):
					status, result = executor.submit(request).result(timeout=30)
				self.assertEqual((status, result), (200, {"success": True}))
				self.assertEqual(len(created_names), 1)
				self.assertEqual(executor.submit(inspect_records).result(timeout=30), [True])

				with patch.object(
					customer_created, "handle", side_effect=lambda event: write_record(event, fail=True)
				):
					status, result = executor.submit(request).result(timeout=30)
				self.assertEqual((status, result), (500, {"success": False}))
				self.assertEqual(len(created_names), 2)
				self.assertEqual(executor.submit(inspect_records).result(timeout=30), [True, False])
			finally:
				executor.submit(inspect_records, cleanup=True).result(timeout=30)
