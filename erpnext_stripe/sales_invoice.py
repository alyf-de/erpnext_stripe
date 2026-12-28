def disable_einvoice(doc, event=None):
	"""Stripe already issued the invoice, so eu_einvoice must not create an e-invoice for it.

	The profile is fetched from the Customer on every save, if it is empty. This must
	therefore run on `before_validate`: after the fetch, but before eu_einvoice's `validate`.
	"""
	if doc.stripe_id:
		doc.einvoice_profile = None
