import json

import frappe
import stripe

from erpnext_stripe.utils import configure_stripe

EVENT_HANDLERS = {
	"charge.succeeded": "charge_succeeded",
	"customer.created": "customer_created",
	"customer.updated": "customer_updated",
	"invoice.finalized": "invoice_finalized",
}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def handler():
	event = None
	payload = frappe.request.data

	try:
		event = json.loads(payload)
	except json.JSONDecodeError:
		frappe.log_error(title="Stripe Webhook: JSON Decode Error")
		return _failure(400)

	settings = frappe.get_single("ERPNext Stripe Settings")
	api_key = settings.get_password("api_key", raise_exception=False)
	webhook_secret = settings.get_password("webhook_secret", raise_exception=False)
	if not api_key or not webhook_secret:
		return _failure(503)

	configure_stripe(api_key)
	if webhook_secret:
		sig_header = frappe.request.headers.get("stripe-signature")
		try:
			event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
		except stripe.error.SignatureVerificationError:
			frappe.log_error(title="Stripe Webhook: Signature Verification Error")
			return _failure(400)

	if not event or event["type"] not in EVENT_HANDLERS:
		frappe.log_error(title=f"Stripe Webhook: Unhandled Event Type {event['type'] if event else 'None'}")
		return {"success": False}

	# Authenticated webhook; run as Administrator so ERPNext Account permission
	# checks (e.g. get_party_account) succeed.
	frappe.set_user("Administrator")

	# A successful HTTP response commits the request, even if its JSON says success: false.
	frappe.db.savepoint("stripe_webhook")
	try:
		handler_file = EVENT_HANDLERS[event["type"]]
		handler = frappe.get_attr(f"erpnext_stripe.handlers.{handler_file}.handle")
		handler(event)
	except Exception:
		frappe.db.rollback(save_point="stripe_webhook")
		frappe.log_error(
			title="Stripe Webhook: Handler Error",
			message="Stripe event processing failed and was rolled back. The event can be retried.",
		)
		return _failure(500)

	return {"success": True}


def _failure(status):
	frappe.local.response["http_status_code"] = status
	return {"success": False}
